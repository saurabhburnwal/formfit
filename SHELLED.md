# FormFit feature request for Shelled

## Prompt to use in [Shelled](https://app.shelled.ai/)

Build and run a mobile-friendly crop and padding preview for FormFit. Someone filling out an application needs to decide whether a photo will lose important details before they send it for processing. Use an original sample illustration or a test image. Keep files in the browser.

- Let the user choose a photo, then set a target width and height from 1 to 6,000 pixels. Limit output to 24 million pixels. Keep the last valid preview while a field is incomplete. Disable Apply and explain invalid dimensions.
- Show the source and output side by side, stacked on phones. Provide Center crop and Fit with padding. Match the crop to the center. Show clipped regions on the source and use white for padding. Preserve the aspect ratio.
- When the user switches modes, keep the selected dimensions. Add keyboard-accessible controls, Undo and Reset. On Apply, show a copyable JSON object with width, height and resize set to either "crop" or "pad".
- Run this example and show the checks in the session. For a 600 × 400 input and a 200 × 230 target, the cropped preview should have no bars. The padded preview should have a 200 × 133 image with 97 pixels of white padding split across the top and bottom. Enter a width of 0 and check that Apply is disabled. Undo and confirm that the edited settings return.

## What to keep

Keep the Shelled session showing the implementation and the completed checks. Use a working share link, a link to the integrated code or a screenshot of the build and run. A local FormFit screenshot cannot prove Shelled built the preview.

In the private submission form, describe the request, what actually worked, and the steps to reproduce any issue. Each answer needs at least 10 characters. Keep the responses out of the public repository. Check “I built with Shelled” only once you have real proof.
