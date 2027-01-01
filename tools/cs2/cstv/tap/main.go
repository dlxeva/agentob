// Command tap reads a CSTV broadcast (playcast URL) and prints one JSON line per
// 32-tick step for agentob.cstv_feed. It is read-only: HTTP GET, no game commands.
//
// Output lines:
//
//	{"segment":1,"base":47968,"map_name":"de_mirage"}   a match (re)starts here
//	{"tick":0,"src_tick":47968,"wall_ms":...,"players":[...],"events":[...]}
//	{"end":"..."}                                       the broadcast stopped
//
// Ticks count from the segment base. Rows and events use the demoparser2 names
// of agentob.parse_demo, so offline and live input are the same.
package main

import (
	"bufio"
	"context"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"math"
	"net/http"
	"os"
	"os/signal"
	"slices"
	"sort"
	"strconv"
	"strings"
	"time"

	demoinfocs "github.com/markus-wa/demoinfocs-golang/v6/pkg/demoinfocs"
	"github.com/markus-wa/demoinfocs-golang/v6/pkg/demoinfocs/broadcast"
	"github.com/markus-wa/demoinfocs-golang/v6/pkg/demoinfocs/cs"
	"github.com/markus-wa/demoinfocs-golang/v6/pkg/demoinfocs/events"
	"github.com/markus-wa/demoinfocs-golang/v6/pkg/demoinfocs/msg"
	"github.com/markus-wa/demoinfocs-golang/v6/pkg/demoinfocs/sendtables"
)

const step = 32

type row = map[string]any

// tap turns parser callbacks into the 32-tick grid.
type tap struct {
	p       *demoinfocs.Parser
	out     *json.Encoder
	mapName string
	segment int  // 0 or less: waiting for a round start
	starts  bool // a round start arrived in this frame
	joined  bool // a frame with players is done
	base    int
	next    int // next grid tick, relative to base
	round   int
	sampled int // last t-8 sample, relative to base
	players []row
	events  []row
}

func (t *tap) now() int { return t.p.GameState().IngameTick() - t.base }

func (t *tap) add(name string, fields row) {
	if t.segment == 0 || t.now() < 0 {
		return
	}
	fields["event_name"] = name
	fields["tick"] = t.now()
	t.events = append(t.events, fields)
}

func who(fields row, role string, p *cs.Player) row {
	if p != nil {
		fields[role+"_name"] = p.Name()
		fields[role+"_steamid"] = strconv.FormatUint(p.SteamID64(), 10)
	}
	return fields
}

// roundStart opens a segment, or a new one when the round number did not grow:
// a restart after the knife round or a restored backup.
func (t *tap) roundStart() {
	gs := t.p.GameState()
	if gs.IsWarmupPeriod() {
		t.segment, t.players, t.events = -abs(t.segment), nil, nil
		return
	}
	round := gs.TotalRoundsPlayed() + 1
	if t.segment <= 0 || round <= t.round {
		t.segment = abs(t.segment) + 1
		// The snapshot of this tick does not exist yet, so the grid starts at the
		// next multiple of 32 and the round start is reported there.
		t.base = (gs.IngameTick() + step - 1) / step * step
		t.next, t.sampled, t.players, t.events = 0, -1, nil, nil
		t.emit(row{"segment": t.segment, "base": t.base, "map_name": t.mapName})
		t.events = append(t.events, row{"event_name": "round_start", "tick": 0, "round": round})
	} else {
		t.add("round_start", row{"round": round})
	}
	t.round = round
}

func abs(v int) int { return max(v, -v) }

func (t *tap) emit(v row) {
	if err := t.out.Encode(v); err != nil {
		fmt.Fprintln(os.Stderr, "tap: output closed")
		os.Exit(1)
	}
}

func (t *tap) sample(tick int) {
	players := t.p.GameState().Participants().Playing()
	sort.Slice(players, func(i, j int) bool { return players[i].Name() < players[j].Name() })
	for _, p := range players {
		if coaching(p) {
			continue
		}
		pos := p.Position()
		name := ""
		if w := p.ActiveWeapon(); w != nil {
			name = w.String()
		}
		t.players = append(t.players, row{
			"tick": tick, "round": t.round, "player_id": p.Name(), "name": p.Name(),
			"steamid":   strconv.FormatUint(p.SteamID64(), 10),
			"team_name": map[cs.Team]string{cs.TeamTerrorists: "TERRORIST", cs.TeamCounterTerrorists: "CT"}[p.Team()],
			"X":         pos.X, "Y": pos.Y, "Z": pos.Z,
			"yaw": normalize(float64(p.ViewDirectionX())), "pitch": normalize(float64(p.ViewDirectionY())),
			"health": max(0, p.Health()), "armor_value": p.Armor(), "is_alive": p.IsAlive(),
			"active_weapon_name": name, "has_defuser": p.HasDefuseKit(), "is_defusing": p.IsDefusing(),
			"flash_duration": p.BlindDuration().Seconds(), "balance": p.Money(),
		})
	}
}

// coaching reports coaches, who sit on a team without playing.
func coaching(p *cs.Player) bool {
	if p.Entity() == nil {
		return false
	}
	v, ok := p.Entity().PropertyValue("m_iCoachingTeam")
	return ok && v.Any != nil && fmt.Sprint(v.Any) != "0"
}

// normalize maps an angle to (-180, 180].
func normalize(deg float64) float64 {
	deg = math.Mod(deg, 360)
	if deg > 180 {
		return deg - 360
	}
	if deg <= -180 {
		return deg + 360
	}
	return deg
}

// order is DEFAULT_EVENT_NAMES of agentob.parse_demo, which sorts events of one tick.
var order = []string{"player_death", "player_hurt", "weapon_fire", "bomb_planted", "bomb_defused",
	"bomb_exploded", "bomb_begindefuse", "round_freeze_end", "round_start", "round_end", "round_officially_ended"}

func rank(e row) int { return slices.Index(order, e["event_name"].(string)) }

func (t *tap) frame() {
	// The library also reports a round start for the round it joins. Joining after
	// the freeze time would lack that round's plant and kills, so wait for the next.
	if t.starts && (t.joined || t.p.GameState().IsFreezetimePeriod()) {
		t.roundStart()
	}
	t.starts = false
	t.joined = t.joined || len(t.p.GameState().Participants().Playing()) > 0
	if t.segment <= 0 {
		return
	}
	// Some broadcasts skip ticks. A missing grid tick uses the first later frame
	// and never backdates it: events after the grid tick wait for the next step.
	for now := t.now(); now >= t.next; t.next += step {
		t.sample(t.next)
		ready, later := []row{}, []row{}
		for _, e := range t.events {
			if e["tick"].(int) <= t.next {
				ready = append(ready, e)
			} else {
				later = append(later, e)
			}
		}
		sort.SliceStable(ready, func(i, j int) bool {
			if a, b := ready[i]["tick"].(int), ready[j]["tick"].(int); a != b {
				return a < b
			}
			return rank(ready[i]) < rank(ready[j])
		})
		t.emit(row{"tick": t.next, "src_tick": t.base + now, "wall_ms": time.Now().UnixMilli(),
			"players": t.players, "events": ready})
		t.players, t.events = nil, later
	}
	// Closing speed needs the positions 8 ticks before each step.
	if want := t.next - 8; t.now() >= want && t.sampled < want && want >= 0 {
		t.sample(want)
		t.sampled = want
	}
}

func (t *tap) register() {
	p := t.p
	p.OnNetMessage(func(m *msg.CSVCMsg_ServerInfo) { t.mapName = m.GetMapName() })
	p.On(func(events.RoundStart) { t.starts = true })
	p.On(func(events.RoundFreezetimeEnd) { t.add("round_freeze_end", row{}) })
	p.On(func(events.RoundEndOfficial) { t.add("round_officially_ended", row{}) })
	p.On(func(e events.RoundEnd) {
		f := row{}
		if s, ok := map[cs.Team]string{cs.TeamTerrorists: "T", cs.TeamCounterTerrorists: "CT"}[e.Winner]; ok {
			f["winner"] = s
		}
		t.add("round_end", f)
	})
	p.On(func(e events.PlayerHurt) {
		t.add("player_hurt", who(who(row{"dmg_health": e.HealthDamage, "dmg_armor": e.ArmorDamage,
			"weapon": e.WeaponString}, "user", e.Victim), "attacker", e.Attacker))
	})
	// Raw events keep the exact tick, weapon name and damage of the offline tables.
	// The library's own WeaponFire reports grenades some ticks late without a name.
	p.On(func(e events.GenericGameEvent) {
		d := e.Data
		by := func(fields row, role, key string) row {
			if d[key] == nil {
				return fields
			}
			return who(fields, role, p.GameState().Participants().FindByPawnHandle(
				sendtables.Handle(uint32(d[key].GetValLong()))))
		}
		switch e.Name {
		case "weapon_fire":
			t.add(e.Name, by(row{"weapon": d["weapon"].GetValString()}, "user", "userid_pawn"))
		case "player_death":
			t.add(e.Name, by(by(by(row{"weapon": d["weapon"].GetValString(),
				"dmg_health": d["dmg_health"].GetValShort(), "headshot": d["headshot"].GetValBool(),
				"assistedflash": d["assistedflash"].GetValBool()},
				"user", "userid_pawn"), "attacker", "attacker_pawn"), "assister", "assister_pawn"))
		}
	})
	p.On(func(e events.BombPlanted) { t.add("bomb_planted", who(row{}, "user", e.Player)) })
	p.On(func(e events.BombDefuseStart) { t.add("bomb_begindefuse", who(row{}, "user", e.Player)) })
	p.On(func(e events.BombDefused) { t.add("bomb_defused", who(row{}, "user", e.Player)) })
	p.On(func(e events.BombExplode) { t.add("bomb_exploded", who(row{}, "user", e.Player)) })
	p.On(func(events.FrameDone) { t.frame() })
}

// poller retries a fragment that is not there yet. The library waits 1 s and
// longer between tries, which would add up to 2 s of delay.
type poller struct {
	base    http.RoundTripper
	every   time.Duration
	timeout time.Duration
}

func (r poller) RoundTrip(req *http.Request) (*http.Response, error) {
	deadline := time.Now().Add(r.timeout)
	for {
		resp, err := r.base.RoundTrip(req)
		again := err != nil || resp.StatusCode == http.StatusNotFound ||
			resp.StatusCode == http.StatusMethodNotAllowed || resp.StatusCode >= 500
		if !again || req.Context().Err() != nil || time.Now().After(deadline) {
			return resp, err
		}
		if resp != nil {
			_, _ = io.Copy(io.Discard, io.LimitReader(resp.Body, 1<<16))
			resp.Body.Close()
		}
		select {
		case <-req.Context().Done():
			return nil, req.Context().Err()
		case <-time.After(r.every):
		}
	}
}

func main() {
	url := flag.String("url", "", "playcast URL")
	demo := flag.String("demo", "", "read a .dem instead (offline comparison)")
	wait := flag.Duration("wait", 30*time.Second, "give up when no new fragment arrives for this long")
	flag.Parse()
	if (*url == "") == (*demo == "") {
		fmt.Fprintln(os.Stderr, "tap: give exactly one of -url and -demo")
		os.Exit(2)
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt)
	defer stop()

	var src io.Reader
	if *demo != "" {
		f, err := os.Open(*demo)
		if err != nil {
			fmt.Fprintln(os.Stderr, "tap: cannot open demo")
			os.Exit(1)
		}
		defer f.Close()
		src = bufio.NewReaderSize(f, 1<<20)
	} else {
		client := &http.Client{Transport: poller{http.DefaultTransport, 250 * time.Millisecond, *wait}}
		// Library retries on top of ours only need to run once.
		r, err := broadcast.NewReader(ctx, strings.TrimRight(*url, "/"),
			broadcast.WithHTTPClient(client), broadcast.WithTimeout(time.Second))
		if err != nil {
			// The URL can hold a private token, so it is not printed.
			fmt.Fprintln(os.Stderr, "tap: cannot join the broadcast:", strings.ReplaceAll(err.Error(), *url, "<url>"))
			os.Exit(1)
		}
		src = r
	}
	buf := bufio.NewWriter(os.Stdout)
	t := &tap{p: demoinfocs.NewParser(src), out: json.NewEncoder(flusher{buf})}
	t.register()
	err := t.p.ParseToEnd(ctx)
	reason := "finished"
	switch {
	case ctx.Err() != nil:
		reason = "interrupted"
	case errors.Is(err, demoinfocs.ErrUnexpectedEndOfDemo):
		reason = "no new fragment"
	case err != nil:
		fmt.Fprintln(os.Stderr, "tap: parser stopped:", strings.SplitN(err.Error(), "\n", 2)[0])
		t.emit(row{"end": "parser error"})
		os.Exit(1)
	}
	t.emit(row{"end": reason})
}

// flusher hands every line to the reader at once.
type flusher struct{ w *bufio.Writer }

func (f flusher) Write(b []byte) (int, error) {
	n, err := f.w.Write(b)
	if err == nil {
		err = f.w.Flush()
	}
	return n, err
}
