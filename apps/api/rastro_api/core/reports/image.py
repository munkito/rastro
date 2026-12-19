"""La imagen del grafo que manda el navegador (F4b-06): se valida y se vuelve a codificar.

Solo PNG, como mucho 20 MiB, 8.000 px por lado y 16 Mpx en total (a 4 bytes por píxel son 64 MB
de búfer: el API tiene 512 MiB). Pillow comprueba el tamaño antes de descomprimir (bomba de
descompresión) y la imagen se recodifica: al documento solo llegan píxeles, nunca los trozos ni
metadatos que traiga el fichero. La descodificación va en un hilo y de una en una: no bloquea el
bucle de eventos ni suma memoria entre pedidos.
"""

import base64
import binascii
import io

import anyio
import anyio.to_thread

MAX_BYTES = 20 * 1024 * 1024
MAX_SIDE = 8_000
MAX_PIXELS = 16_000_000
# el cuerpo del pedido: la imagen en base64 (4/3) y algo de margen para el resto de campos
REPORT_MAX_BODY_BYTES = 28 * 1024 * 1024


class BadImage(ValueError):
    pass


_LIMITER = anyio.CapacityLimiter(1)


async def decode_png_async(b64: str) -> bytes:
    """`decode_png` fuera del bucle de eventos y con una sola descodificación a la vez."""
    return await anyio.to_thread.run_sync(decode_png, b64, limiter=_LIMITER)


def decode_png(b64: str) -> bytes:
    if len(b64) > (MAX_BYTES * 4) // 3 + 4:
        raise BadImage("too_large")
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise BadImage("not_base64") from None
    return clean_png(raw)


def clean_png(raw: bytes) -> bytes:
    from PIL import Image

    if len(raw) > MAX_BYTES or not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise BadImage("not_png")
    try:
        with Image.open(io.BytesIO(raw), formats=["PNG"]) as img:
            w, h = img.size
            if w < 1 or h < 1 or w > MAX_SIDE or h > MAX_SIDE or w * h > MAX_PIXELS:
                raise BadImage("too_large")
            img.load()
            out = io.BytesIO()
            if img.mode in ("RGB", "RGBA"):  # sin copiar: convert() al mismo modo duplica el búfer
                img.save(out, "PNG", optimize=False)
            else:
                img.convert("RGBA" if "A" in img.getbands() else "RGB").save(
                    out, "PNG", optimize=False
                )
    except BadImage:
        raise
    except Exception:  # Pillow lanza de todo con un fichero dañado
        raise BadImage("not_png") from None
    return out.getvalue()
