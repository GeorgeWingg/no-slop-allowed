---
name: audio-first
description: Start the ad from a finished, real music track and cut the picture to its beats. Use before planning any shot.
---

# What the skill is about
The ads that hold attention are cut to a finished track, not scored afterwards. Sound comes first, picture second.
(Adapted from the method Donald Jewkes and Pleometric published for agent-made films.)

# When to use the skill
- At the very start of an attempt, before you decide shots or durations.

# What to do
1. Pick the track. `tk.tracks()` lists the team's bank of real, licensed tracks; the task lists the ones research picked for this brand. Never synthesise music, beats or melodies in code.
2. Load it: `audio, bpm, beat_times = tk.music(track_id, seconds)`. It starts on a beat at the track's most energetic stretch.
3. Plan on the grid. Write the shot list as beat numbers, not seconds: "beats 0-3 hold on the product, beat 4 the finger comes in, beat 8 cut to macro". Every cut and every on-screen action lands on a value from `beat_times`.
4. Put the one product sound (a key going down, a cap turning) on the exact frame it happens: `tk.place(track, tk.click(level=0.3), t)`. Keep it under the music.
5. End on a beat. Let the track's fade carry the end card.

# Check before you evaluate
- Is every cut on a beat time? Is anything on screen changing between beats with no reason?
- Does the first half second have sound? Silence at the start loses the viewer.
