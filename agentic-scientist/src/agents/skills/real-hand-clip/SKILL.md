---
name: real-hand-clip
description: Get real motion by having fal video start on the real product photo and make a real hand do one exact thing. Use whenever the ad needs something to physically happen.
---

# What the skill is about
Sliding and zooming stills is not motion. A real hand doing one thing to the real product is what makes an ad feel shot.
A video model given the real photo as its first frame keeps the product true and adds the hand. Vague prompts give mush;
exact prompts give a finger on the right key.

# When to use the skill
- First, check the clips already made for this brief: `tk.clips()` and the task's "Moving clips" section. Use those when they fit.
- Make your own clip only when your idea needs an action that is not there. One extra clip per attempt.

# What to do
1. Compose the start frame yourself, 1080x1920: the real photo (`tk.asset`, `tk.cutout`, `tk.put`) on the brand's ground, with empty space where the hand will come in.
2. Write the action with all five parts:
   - where the hand enters ("from the bottom right edge")
   - the exact part it touches and where that part is ("the orange RECORD key in the bottom row, second from the right")
   - the one thing it does, once ("presses it once: the key travels down, then springs back up")
   - what the product does in response ("the dark display at the top lights up with white digits")
   - that the hand leaves ("the hand withdraws the way it came")
3. Always end the prompt with these rules, word for word:
   "The product is rigid: it does not bend, grow parts or change shape, colour or printed labels. Locked-off camera: no zoom, no pan, no cuts. The same plain background and soft even light throughout. One real adult hand only, natural skin, no face, no body. Photorealistic. Nothing else in the frame moves."
4. `tk.fal_animate(frame, prompt, 5, out_path, fast=True)` returns in about 30 seconds (480p). Ask for it before you build anything else.
5. Read two frames of the clip. Use it only if the product is intact and the hand did the thing. Otherwise use less of it, or drop it.
6. Never hold a clip on screen. The generated product is soft and its print garbled. Use under 1.5 s of the hand arriving, then hard-cut to the real photo on the frame the finger lands, with the beat and the product's sound on that cut. If the product responds (a screen lights), the cut goes to the real photo of that state.

# Using a clip well
- Find the frame where the action lands (the key at the bottom of its travel) and put a beat and the product sound on that frame.
- Use one to three seconds of it. Do not loop the same press again and again.
- You may slow it, reverse it, or hold its last frame. Do not stretch or recolour the product.
