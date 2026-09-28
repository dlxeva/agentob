#!/usr/bin/env python3
"""Get Twitch VOD playback token via public GQL, print HLS master URL."""
import json, urllib.request, urllib.parse, sys

VIDEO_ID = sys.argv[1] if len(sys.argv) > 1 else "2883914186"
CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"

query = """
query PlaybackAccessToken($login: String!, $isLive: Boolean!, $vodID: ID!, $isVod: Boolean!, $playerType: String!) {
  streamPlaybackAccessToken(channelName: $login, params: {platform: "web", playerBackend: "mediaplayer", playerType: $playerType}) @include(if: $isLive) { value signature __typename }
  videoPlaybackAccessToken(id: $vodID, params: {platform: "web", playerBackend: "mediaplayer", playerType: $playerType}) @include(if: $isVod) { value signature __typename }
}
"""

body = {
    "operationName": "PlaybackAccessToken",
    "variables": {"login": "", "isLive": False, "vodID": VIDEO_ID, "isVod": True, "playerType": "site"},
    "query": query,
}

req = urllib.request.Request(
    "https://gql.twitch.tv/gql",
    data=json.dumps(body).encode(),
    headers={"Client-ID": CLIENT_ID, "Content-Type": "application/json"},
)
with urllib.request.urlopen(req, timeout=30) as r:
    data = json.loads(r.read())

tok = data["data"]["videoPlaybackAccessToken"]
params = urllib.parse.urlencode({
    "allow_source": "true",
    "allow_audio_only": "true",
    "nauth": tok["value"],
    "nauthsig": tok["signature"],
    "player": "twitchweb",
    "supported_codecs": "av1,h264",
    "p": "1234567",
    "type": "any",
})
print("https://usher.ttvnw.net/vod/%s.m3u8?%s" % (VIDEO_ID, params))
