# Changelog

## 1.0.0

- **How it works, in pictures.** The README now explains the voice pipeline, the action models, the Paint
  fast path, stopping and the glass button with diagrams, and lists many more things to say.
- OpenAI reasoning models newer than GPT-5 (GPT-6 and later) also think briefly.
- **Drawing in Paint works.** "Draw an elephant in Paint" now runs as fixed steps: open Paint, maximise it,
  pick the Pencil, find the white canvas and draw. Built-in drawings: elephant, house, sun, tree, flower,
  heart, star, cat, fish, car, boat, smiley, butterfly, bird, cloud, mountain, rainbow, rocket. Anything
  else is one short request to your model for a line sketch, saved for next time. Colours ("a red house")
  are picked when Paint shows them.
- New `sketch "subject" X Y W H` command, so the model draws a whole picture in one line on any canvas.
- **No more "the model is not responding".** Room for longer replies (4096 tokens, was 1024), reasoning models
  think briefly, 120 s to answer (was 60 s), automatic retries on timeouts, dropped connections, rate limits
  and busy servers, and an empty reply is asked again (3 tries) instead of ending the task.
- **"Stop" stops everything at once**: it closes the model request even while the model is still thinking,
  cuts a pen stroke or long text short mid-way, and works while a task is still starting. More ways to say
  it: "please stop", "okay stop it", "cancel that", "that's enough".
- "Draw", "sketch" and "paint" are recognised as requests without asking the model first.
- **Celebration**: a confetti burst, rings and stars around the glass button when a task is done.
  Settings > Safety > Celebrate finished tasks.
