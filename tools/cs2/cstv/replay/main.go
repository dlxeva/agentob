// Command replay serves a .dem as a live CSTV broadcast on 127.0.0.1, so the
// adapter can be tested without a CS2 server. It is a simulator: real servers
// cut fragments themselves.
package main

import (
	"bufio"
	"bytes"
	"encoding/binary"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"time"

	"github.com/golang/snappy"
	"github.com/markus-wa/demoinfocs-golang/v6/pkg/demoinfocs/msg"
	"google.golang.org/protobuf/proto"
)

const (
	rate     = 64
	fragment = 3 * rate // ticks, the CS2 default of 3 seconds
	behind   = 8        // Valve's reference relay starts viewers 8 fragments back
)

type recording struct {
	start, full []byte
	tick        int32
	deltas      [][]byte
}

func check(err error) {
	if err != nil {
		fmt.Fprintln(os.Stderr, "replay:", err)
		os.Exit(1)
	}
}

// frame encodes one demo command in the broadcast layout.
func frame(cmd uint64, tick int32, payload []byte) []byte {
	b := binary.AppendUvarint(nil, cmd)
	b = binary.LittleEndian.AppendUint32(b, uint32(tick))
	b = append(b, 0)
	b = binary.LittleEndian.AppendUint32(b, uint32(len(payload)))
	return append(b, payload...)
}

func load(path string, from int) (*recording, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	r := bufio.NewReaderSize(f, 1<<20)
	if _, err = r.Discard(16); err != nil {
		return nil, err
	}
	rec, synced := &recording{}, false
	tables := map[string]*msg.CDemoStringTablesTableT{}
	for {
		cmd, err := binary.ReadUvarint(r)
		if err != nil {
			return nil, err
		}
		rawTick, err := binary.ReadUvarint(r)
		if err != nil {
			return nil, err
		}
		size, err := binary.ReadUvarint(r)
		if err != nil {
			return nil, err
		}
		if size > 1<<28 {
			return nil, fmt.Errorf("corrupt demo")
		}
		p := make([]byte, size)
		if _, err = io.ReadFull(r, p); err != nil {
			return nil, err
		}
		tick, kind := int32(uint32(rawTick)), msg.EDemoCommands(cmd&^64)
		if kind == msg.EDemoCommands_DEM_Stop {
			break
		}
		packet := kind == msg.EDemoCommands_DEM_Packet || kind == msg.EDemoCommands_DEM_SignonPacket
		if cmd&64 != 0 && (packet || kind == msg.EDemoCommands_DEM_FullPacket) {
			if p, err = snappy.Decode(nil, p); err != nil {
				return nil, err
			}
			cmd &^= 64
		}
		if packet {
			var m msg.CDemoPacket
			if err = proto.Unmarshal(p, &m); err != nil {
				return nil, err
			}
			p = m.GetData()
		}
		if kind == msg.EDemoCommands_DEM_FullPacket {
			var m msg.CDemoFullPacket
			if err = proto.Unmarshal(p, &m); err != nil {
				return nil, err
			}
			// A demo repeats only the string tables that changed since the last full
			// packet. A broadcast /full has to stand alone, otherwise late joiners
			// lack class baselines and lose weapons, shots and plants.
			for _, t := range m.GetStringTable().GetTables() {
				tables[t.GetTableName()] = t
			}
			if rec.full == nil && int(tick) >= from {
				all := &msg.CDemoStringTables{}
				for _, t := range tables {
					all.Tables = append(all.Tables, t)
				}
				m.StringTable = all
				if p, err = proto.Marshal(&m); err != nil {
					return nil, err
				}
				rec.full, rec.tick = frame(cmd, tick, p), tick
			}
			continue
		}
		b := frame(cmd, tick, p)
		if !synced {
			rec.start = append(rec.start, b...)
			synced = kind == msg.EDemoCommands_DEM_SyncTick
			continue
		}
		if rec.full == nil {
			continue
		}
		i := int(tick-rec.tick) / fragment
		for len(rec.deltas) <= i {
			rec.deltas = append(rec.deltas, nil)
		}
		rec.deltas[i] = append(rec.deltas[i], b...)
	}
	if rec.full == nil {
		return nil, fmt.Errorf("no full packet after the requested tick")
	}
	return rec, nil
}

// relay releases fragment n once its last tick has happened on the clock.
type relay struct {
	rec    *recording
	begun  time.Time
	period time.Duration
	drop   int // fragment answered with 404 for a while, -1 for none
	until  time.Duration
}

func (s *relay) released() int {
	return min(len(s.rec.deltas), int(time.Since(s.begun)/s.period))
}

func (s *relay) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	var n int
	var field string
	if r.URL.Path == "/sync" {
		// The join point is fixed to the one full snapshot we have.
		if s.released() <= behind {
			http.Error(w, "not ready", http.StatusMethodNotAllowed)
			return
		}
		_ = json.NewEncoder(w).Encode(map[string]any{"tick": s.rec.tick, "endtick": s.rec.tick + fragment,
			"fragment": 1, "signup_fragment": 0, "tps": rate, "keyframe_interval": 3, "protocol": 5})
		return
	}
	if _, err := fmt.Sscanf(r.URL.Path, "/%d/%s", &n, &field); err != nil {
		http.NotFound(w, r)
		return
	}
	var b []byte
	switch {
	case field == "start" && n == 0:
		b = s.rec.start
	case field == "full" && n == 1:
		b = s.rec.full
	case field == "delta" && n >= 1 && n <= s.released() &&
		(n != s.drop || time.Since(s.begun) > time.Duration(n)*s.period+s.until):
		b = s.rec.deltas[n-1]
	default:
		http.NotFound(w, r)
		return
	}
	_, _ = io.Copy(w, bytes.NewReader(b))
}

func main() {
	demo := flag.String("demo", "", "CS2 .dem")
	from := flag.Int("from", 0, "start at the first full packet at or after this tick")
	seconds := flag.Int("seconds", 0, "stop after this much match time (0: all)")
	speed := flag.Float64("speed", 1, "match seconds per real second")
	port := flag.Int("port", 0, "")
	drop := flag.Int("drop", -1, "hold back this fragment")
	dropFor := flag.Duration("drop-for", 5*time.Second, "how long to hold it back")
	flag.Parse()
	rec, err := load(*demo, *from)
	check(err)
	if n := (*seconds + 2) / 3; *seconds > 0 && n < len(rec.deltas) {
		rec.deltas = rec.deltas[:n]
	}
	l, err := net.Listen("tcp", fmt.Sprintf("127.0.0.1:%d", *port))
	check(err)
	s := &relay{rec: rec, begun: time.Now(), period: time.Duration(3 / *speed * float64(time.Second)),
		drop: *drop, until: *dropFor}
	check(json.NewEncoder(os.Stdout).Encode(map[string]any{"url": "http://" + l.Addr().String(),
		"tick": rec.tick, "begun_ms": s.begun.UnixMilli(), "fragments": len(rec.deltas), "speed": *speed}))
	check(http.Serve(l, s))
}
