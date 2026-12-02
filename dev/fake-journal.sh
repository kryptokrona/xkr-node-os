#!/bin/bash
# Development stand-in for `journalctl -u xkrd -o cat`: xkrd --log-json lines, with invites.
cat <<'L'
{"timestamp":"2026-11-27T18:00:01.120Z","level":"INFO","fields":{"message":"xkrd starting","version":"1.0.0-alpha"},"target":"xkrd"}
{"timestamp":"2026-11-27T18:00:02.410Z","level":"INFO","fields":{"message":"database opened","height":2629400},"target":"xkrd::chain"}
{"timestamp":"2026-11-27T18:00:09.002Z","level":"INFO","fields":{"message":"private topic announced on the DHT","topic":"private-sync","key":"5d1f"},"target":"xkrd::hyper"}
{"timestamp":"2026-11-27T18:00:09.003Z","level":"INFO","fields":{"message":"private node invite (console: invite)","invite":"xkr:9f2c4e1b7a0d3c5e8f6a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8091a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f90a1b2c3d4e5f6071829304a5b6c7d8e9f00112233445566778899aabbccddeeff00"},"target":"xkrd::hyper"}
{"timestamp":"2026-11-27T18:00:10.500Z","level":"INFO","fields":{"message":"Hugin app invite of the private node (console: invite)","invite":"SEKReYU57DLLvUjNzmjVhaK7jqc8SdZZ3cyKJS5f4gWXK4NQQYChzKUUwzCGhgqUPkWQypeR94rqpgMPjXWG9ijnZKNw2LWXnZU1a6d4c2"},"target":"xkrd::hyper"}
{"timestamp":"2026-11-27T18:01:00.000Z","level":"INFO","fields":{"message":"synchronized","height":2631400,"peers":23},"target":"xkrd::sync"}
L
