---
name: watch-and-fix
description: Look at your own cut the way a viewer would, find the weakest second, and redo only that. Use after every evaluation.
---

# What the skill is about
The judge gives one number and one biggest problem. You can see more than that by looking at the frames yourself.
Nobody ships a cut they have not watched.

# When to use the skill
- After every evaluation, before you decide what to change.

# What to do
1. Read `contact_sheet.jpg` from the evaluation's results directory, next to the brand reference sheet named in the task.
2. Go through it frame by frame and answer plainly:
   - First frame: would a thumb stop? Is something already happening?
   - Would the brand publish each frame? Colours, type, composition, restraint.
   - Is the product real and intact in every frame?
   - Does something physically happen, or is it stills sliding around?
   - Are any two frames the same picture? Is anything repeated without a reason?
   - Are the words the brand's own?
3. Read the judge's `biggest_problem` and each low score's reason in `metrics.json`.
4. Pick the single weakest second and fix exactly that in the next program. Do not rebuild what works.
5. If you want to check a moment the sheet does not show, pull that frame with ffmpeg and read it.

# Stop rule
- If the clock is nearly out, do not start a change you cannot evaluate. An evaluated cut exists; an unevaluated one does not.
