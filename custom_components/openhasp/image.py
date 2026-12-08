"""Image processing and serving functions."""

import logging
import struct
import tempfile

from PIL import Image, ImageOps, ImageColor
from aiohttp import hdrs, web
from homeassistant.components.http.static import CACHE_HEADERS
from homeassistant.components.http.view import HomeAssistantView
import voluptuous as vol 
import requests

from .const import DATA_IMAGES, DOMAIN

_LOGGER = logging.getLogger(__name__)


def image_to_rgb565(in_image, size, fitscreen, bgcolor="#000000"):
    """Transform image to rgb565 format according to LVGL requirements."""
    try:
        if in_image.startswith("http"):
            im = Image.open(requests.get(in_image, stream=True).raw)
        else:
            im = Image.open(in_image)
    except Exception:
        _LOGGER.error("Failed to open %s", in_image)
        return None
    
    # Validate dimensions
    original_width, original_height = im.size
    width, height = size
    
    if original_width <= 0 or original_height <= 0:
        raise vol.Invalid("Source image has invalid dimensions")
    
    if any(dim is not None and dim <= 0 for dim in (width, height)):
        raise vol.Invalid("Width and height must be greater than zero")
    
    # Resolve missing dimensions using source aspect ratio
    if width is None and height is None:
        width, height = original_width, original_height
    elif width is None:
        width = round(height * original_width / original_height)
    elif height is None:
        height = round(width * original_height / original_width)
    
    # Limit longest side to 1280
    scale = min(1.0, 1280 / max(width, height))
    width = max(1, round(width * scale))
    height = max(1, round(height * scale))

    if fitscreen is True:
        # Cover: crop to exact dimensions
        im = ImageOps.fit(
            im,
            (width, height),
            method=Image.Resampling.LANCZOS,
        )
    else:
        # Scale proportionally, up or down
        im = ImageOps.contain(
            im,
            (width, height),
            method=Image.Resampling.LANCZOS,
        )
    
        if fitscreen is None:
            # Contain: letterbox to exact dimensions
            bgcolor = ImageColor.getrgb(bgcolor)
            canvas = Image.new("RGB", (width, height), bgcolor)
            canvas.paste(
                im.convert("RGB"),
                ((width - im.width) // 2, (height - im.height) // 2),
            )
            im = canvas

    width, height = im.size  # actual size after resize

    out_image = tempfile.NamedTemporaryFile(mode="w+b")

    out_image.write(struct.pack("I", height << 21 | width << 10 | 4))

    img = im.convert("RGB")

    for pix in img.getdata():
        r = (pix[0] >> 3) & 0x1F
        g = (pix[1] >> 2) & 0x3F
        b = (pix[2] >> 3) & 0x1F
        out_image.write(struct.pack("H", (r << 11) | (g << 5) | b))

    _LOGGER.debug(
        "image_to_rgb565 out_image: %s - %s > %s",
        out_image.name,
        (original_width, original_height),
        im.size,
    )

    out_image.flush()

    return out_image


class ImageServeView(HomeAssistantView):
    """View to download images."""

    url = "/api/openhasp/serve/{image_id}"
    name = "api:openhasp:serve"
    requires_auth = False

    def __init__(self) -> None:
        """Initialize image serve view."""

    async def get(self, request: web.Request, image_id: str):
        """Serve image."""

        hass = request.app["hass"]
        target_file = hass.data[DOMAIN][DATA_IMAGES].get(image_id)
        if target_file is None:
            _LOGGER.error("Unknown image_id %s", image_id)
            return web.HTTPNotFound()

        _LOGGER.debug("Get Image %s form %s", image_id, target_file.name)

        return web.FileResponse(
            target_file.name, headers={**CACHE_HEADERS, hdrs.CONTENT_TYPE: "image/bmp"}
        )
