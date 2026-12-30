"""The Gemini image models, one constant per class (image-model audit IM-1, IM-2, IM-6, owner 2026-11-18).

Google lists ``gemini-3-pro-image-preview`` and ``gemini-3.1-flash-image-preview`` as shut down (earliest
date June 25, 2026). Every call site that drew with them reads these constants, so the next model change is
one line here. No environment variable overrides them (IM-6).

``gemini-2.5-flash-image`` (storyboard editor; shutdown March 15, 2027) moves in a later phase (IM-4). The
RC3 Bible draws with its own setting, ``rc3_bible_image_model`` (E2-6 V-2).

This module imports nothing, so prompt modules can read it without import cycles.
"""

# Pro class: shared image provider, RC3 frames and sheets, panel and colorizer "gemini". $0.134 per 1K/2K image.
GEMINI_IMAGE_PRO_MODEL = "gemini-3-pro-image"

# Flash class: inpaint, panel and colorizer "gemini_flash", webtoon reframe. $0.067 per 1K image.
GEMINI_IMAGE_FLASH_MODEL = "gemini-3.1-flash-image"

# 12-17 (owner: "semua draw image termasuk di step 3 gunakan juga dari openAI"): the OpenAI image model every draw uses
# when ``image_draw_provider`` is "openai" (benchmark X-2: about $0.07 per 1376x768 high picture).
OPENAI_IMAGE_MODEL = "gpt-image-2.6-sunburst"

# #1200: BytePlus Seedream 4.5, drawn when a picture task routes to "seedream". $0.04 per output picture.
SEEDREAM_IMAGE_MODEL = "seedream-4-5-251128"

# Seedream 5.5, drawn when the project picks it. $0.02 per output picture at the size we ask, $0.008 per input picture.
SEEDREAM_5_5_IMAGE_MODEL = "dola-seedream-5-5-261028"
