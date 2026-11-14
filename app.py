"""Viking Tax Free Design Studio — two new promotional layouts.

Local Gradio app. Run: python app.py
Dependencies: gradio, pillow (optional: rembg[cpu], ddgs, requests)
"""
from __future__ import annotations

import csv
from datetime import datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from io import BytesIO
from pathlib import Path
import re
import uuid

import gradio as gr
from PIL import Image, ImageDraw, ImageFont, ImageOps

BASE = Path(__file__).resolve().parent
PRODUCTS_FILE = BASE / 'products.csv'
IMAGES_DIR = BASE / 'assets' / 'products'
FONTS_DIR = BASE / 'assets' / 'fonts'
OUTPUTS = BASE / 'outputs'
IMAGES_DIR.mkdir(parents=True, exist_ok=True)
OUTPUTS.mkdir(parents=True, exist_ok=True)

RED = (243, 46, 35, 255)
WHITE = (255, 255, 255, 255)
PANEL = (238, 238, 238, 255)
TEXT = (38, 38, 38, 255)
SOFT_RED = (204, 86, 79, 255)
FORMATS = {'A4 Poster': (2480, 3508), 'Special Price': (2362, 886)}
CENTS_RATIO = .42
EURO_RATIO = .70

# Sharp Sans is used ONLY for Special Price, product name and Save.
PROMO_FONT_FILE = FONTS_DIR / 'SharpSansDispNo1Cyr-BoldItalic.ttf'


# ---------- Fonts / drawing ----------
@lru_cache(maxsize=512)
def font(size: int, style='regular'):
    candidates = {
        'regular': ['OpenSans-Regular.ttf', 'OpenSans-Regular.otf'],
        'bold': ['OpenSans-Bold.ttf', 'OpenSans-Bold.otf'],
        'extrabold': ['OpenSans-ExtraBold.ttf', 'OpenSans-ExtraBold.otf', 'OpenSans-Bold.ttf'],
        'bolditalic': ['OpenSans-BoldItalic.ttf', 'OpenSans-BoldItalic.otf', 'OpenSans-Bold.ttf'],
    }[style]
    for name in candidates:
        p = FONTS_DIR / name
        if p.exists():
            return ImageFont.truetype(str(p), int(size))
    for p in sorted(FONTS_DIR.glob('*')):
        if p.suffix.lower() in ('.ttf', '.otf') and 'opensans' in p.name.lower().replace(' ', ''):
            f = ImageFont.truetype(str(p), int(size))
            try:
                axes = f.get_variation_axes()
                values = []
                for a in axes:
                    name = a['name'].decode(errors='ignore') if isinstance(a['name'], bytes) else a['name']
                    values.append(min(a['maximum'], max(a['minimum'], {'regular': 400, 'bold': 700, 'extrabold': 800, 'bolditalic': 700}[style])) if 'weight' in name.lower() else a['default'])
                if axes:
                    f.set_variation_by_axes(values)
            except (AttributeError, OSError, TypeError, ValueError):
                pass
            return f
    raise FileNotFoundError('Open Sans fonts missing: put OpenSans-Regular.ttf, OpenSans-Bold.ttf and OpenSans-ExtraBold.ttf in assets/fonts/')



@lru_cache(maxsize=256)
def promo_font(size: int):
    if not PROMO_FONT_FILE.is_file():
        raise FileNotFoundError(
            'Promo font missing. Copy SharpSansDispNo1Cyr-BoldItalic.ttf '
            'into assets/fonts/.'
        )
    return ImageFont.truetype(str(PROMO_FONT_FILE), int(size))


def fit_promo(draw, text, max_width, max_size, min_size=18):
    # Separate font selection so regular/price fonts never change.
    for size in range(max_size, min_size - 1, -2):
        selected = promo_font(size)
        if measure(draw, text, selected)[0] <= max_width:
            return selected
    raise ValueError(f'Promo text is too long for this design: {text}')

def measure(draw, text, f):
    l, t, r, b = draw.textbbox((0, 0), str(text), font=f)
    return r-l, b-t, l, t


def visible(draw, text, x, y, f, fill):
    _, _, left, top = measure(draw, text, f)
    draw.text((round(x-left), round(y-top)), str(text), font=f, fill=fill)


def centered(draw, text, cx, y, f, fill):
    w, _, _, _ = measure(draw, text, f)
    visible(draw, text, cx - w/2, y, f, fill)


def fit_text(draw, text, max_width, max_size, min_size=18, style='regular'):
    text = ' '.join(str(text).strip().split())
    if not text:
        return font(max_size, style)
    for size in range(max_size, min_size-1, -2):
        f = font(size, style)
        if measure(draw, text, f)[0] <= max_width:
            return f
    raise ValueError(f'Text is too long for this design: {text[:80]}')


def price_number(value):
    raw = str(value).strip().replace('€', '').replace(' ', '').replace(',', '.')
    try:
        result = Decimal(raw).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError):
        raise ValueError('Enter a valid price, for example 59.95')
    if not result.is_finite() or result < 0 or result >= 100000:
        raise ValueError('Invalid price amount.')
    return result


def formatted(value):
    return f'{price_number(value):.2f}'.replace('.', ',') + '€'


def draw_price(draw, value, center_x, top, max_width, max_height, max_font_size, color=RED):
    """Centered price, cents elevated, euro at 70% of main font size."""
    whole, cents = f'{price_number(value):.2f}'.split('.')
    for size in range(max_font_size, 30, -2):
        fonts = [font(size, 'extrabold'), font(round(size * CENTS_RATIO), 'extrabold'), font(round(size * EURO_RATIO), 'extrabold')]
        parts = [whole, cents if cents != '00' else '', '€']
        widths = [measure(draw, s, f)[0] if s else 0 for s, f in zip(parts, fonts)]
        gaps = [round(size * .012) if parts[1] else 0, round(size * .012)]
        total = sum(widths) + sum(gaps)
        height = max(measure(draw, s, f)[1] for s, f in zip(parts, fonts) if s)
        if total <= max_width and height <= max_height:
            break
    else:
        raise ValueError('Price does not fit.')
    x = center_x - total/2
    visible(draw, whole, x, top, fonts[0], color)
    x += widths[0] + gaps[0]
    if parts[1]:
        visible(draw, parts[1], x, top, fonts[1], color)
        x += widths[1]
    x += gaps[1]
    visible(draw, '€', x, top, fonts[2], color)
    return top + height


def round_rectangle(draw, box, radius, color):
    draw.rounded_rectangle(tuple(map(int, box)), radius=int(radius), fill=color)


def draw_header(draw, canvas_width, text='Special Price', horizontal=False):
    """Rounded-top brand banner; shelf banner sits over RIGHT text column."""
    if horizontal:
        # Reference: small tab at top center of the text/price area.
        center_x, width, height, radius = 1640, 645, 133, 38
        text_top, text_size = 31, 76
    else:
        # Reference: large tab centered on the A4 poster.
        center_x, width, height, radius = canvas_width / 2, 1150, 260, 67
        text_top, text_size = 55, 148

    x1 = center_x - width / 2
    # Tab rises above the page to give straight top corners.
    round_rectangle(draw, (x1, -65, x1 + width, height), radius, RED)
    title_font = fit_promo(draw, text, width - 100, text_size, 35)
    centered(draw, text, center_x, text_top, title_font, WHITE)


def draw_save(draw, amount, cx, cy, radius, small=False):
    """Viking-red saving circle. 'Save' uses Sharp Sans; amount Open Sans."""
    if amount is None or amount <= 0:
        return
    draw.ellipse((cx-radius, cy-radius, cx+radius, cy+radius), fill=RED)
    save_font = fit_promo(draw, 'Save', radius * 1.75,
                          round(radius * (.53 if small else .54)), 18)
    centered(draw, 'Save', cx, cy - radius * .47, save_font, WHITE)
    amount_text = f'{int(amount)}€' if amount == amount.to_integral_value() else formatted(amount)
    amount_font = fit_text(draw, amount_text, radius * 1.75,
                           round(radius * .56), 20, 'extrabold')
    centered(draw, amount_text, cx, cy + radius * .08, amount_font, WHITE)


# ---------- Product image / database ----------
def find_image(sku):
    sku = str(sku).strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]+', sku):
        return None
    for ext in ('.png', '.jpg', '.jpeg', '.webp', '.PNG', '.JPG'):
        file = IMAGES_DIR / f'{sku}{ext}'
        if file.exists():
            return file
    return None


def load_image(sku, mode, uploaded=None):
    source = uploaded or find_image(sku)
    if source is None:
        raise FileNotFoundError(f'No product image for SKU {sku}. Upload a photo or save {sku}.png in assets/products.')
    with Image.open(source) as raw:
        image = ImageOps.exif_transpose(raw).convert('RGBA')
    if mode == 'Remove Background (AI)':
        try:
            from rembg import remove, new_session
        except ImportError as exc:
            raise RuntimeError('Install AI background removal using: uv pip install "rembg[cpu]"') from exc
        data = BytesIO()
        image.save(data, format='PNG')
        output = remove(data.getvalue(), session=background_session())
        image = Image.open(BytesIO(output)).convert('RGBA')
    # Remove transparent padding, but never erase opaque dark/white product pixels.
    alpha = image.getchannel('A')
    bounds = alpha.getbbox()
    return image.crop(bounds) if bounds else image


@lru_cache(maxsize=1)
def background_session():
    from rembg import new_session
    return new_session('u2net')


def paste_product(canvas, image, area, zoom=1.0):
    x1, y1, x2, y2 = area
    max_w, max_h = x2-x1, y2-y1
    image = image.copy()
    # Fit within available area first, then zoom, clipping strictly to the panel.
    scale = min(max_w/image.width, max_h/image.height) * max(.6, min(zoom, 1.5))
    scaled = image.resize((max(1, round(image.width*scale)), max(1, round(image.height*scale))), Image.Resampling.LANCZOS)
    product_layer = Image.new('RGBA', (max_w, max_h), (0, 0, 0, 0))
    px = (max_w-scaled.width)//2
    py = (max_h-scaled.height)//2
    product_layer.alpha_composite(scaled, (px, py))
    canvas.alpha_composite(product_layer, (x1, y1))


def load_product(sku):
    if not PRODUCTS_FILE.exists():
        return None
    with PRODUCTS_FILE.open('r', encoding='utf-8-sig', newline='') as handle:
        for row in csv.DictReader(handle):
            if str(row.get('sku', '')).strip() == str(sku).strip():
                return row
    return None


def load_sku(sku):
    try:
        product = load_product(sku)
        image = find_image(sku)
        if product is None:
            return ('', '', '', '', '', '', str(image) if image else None,
                    f'SKU {sku} is not in products.csv. You can enter its details manually.')
        return (
            product.get('brand', '').strip() or product.get('name', '').strip(),
            product.get('variant', '').strip(),
            product.get('size', '').strip(),
            product.get('price', '').strip(),
            product.get('normal_price', '').strip(),
            product.get('savings', '').strip(),
            str(image) if image else None,
            f'SKU {sku} loaded. ' + ('Image found.' if image else 'Image missing: upload one.'),
        )
    except Exception as exc:
        return ('', '', '', '', '', '', None, f'Error: {exc}')


# ---------- Reference-matched layouts ----------
def create_a4(image, brand, variant, description, price, old_price, saving, zoom):
    w, h = FORMATS['A4 Poster']
    canvas = Image.new('RGBA', (w, h), WHITE)
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((70, 72, w-70, h-75), outline=(110, 110, 110, 255), width=3)

    # Product panel and top banner
    round_rectangle(draw, (155, 165, w-155, 2130), 70, PANEL)
    draw_header(draw, w)
    paste_product(canvas, image, (260, 300, w-260, 1980), zoom)

    # Save bubble overlapping lower right of the product panel
    draw_save(draw, saving, w-540, 1710, 296)

    cx = w / 2
    brand = str(brand).strip()
    if brand:
        f = fit_promo(draw, brand, w-300, 160, 54)
        centered(draw, brand, cx, 2240, f, RED)
    second = ' '.join(x.strip() for x in (variant, description) if str(x).strip())
    if second:
        f = fit_text(draw, second, w-330, 65, 32, 'regular')
        centered(draw, second, cx, 2410, f, SOFT_RED)

    draw_price(draw, price, cx, 2640, w-330, 555, 585)
    if old_price is not None:
        label = f'Ordinary price {formatted(old_price)}'
        f = fit_text(draw, label, w-400, 56, 28, 'regular')
        centered(draw, label, cx, 3235, f, SOFT_RED)
    return canvas


def create_shelf(image, brand, variant, description, price, old_price, saving, zoom):
    w, h = FORMATS['Special Price']
    canvas = Image.new('RGBA', (w, h), WHITE)
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((8, 8, w-9, h-9), outline=(175, 175, 175, 255), width=2)

    # Left product panel and small banner at top center
    round_rectangle(draw, (65, 60, 890, 821), 60, PANEL)
    draw_header(draw, w, horizontal=True)
    paste_product(canvas, image, (145, 100, 825, 772), zoom)
    draw_save(draw, saving, 745, 253, 142, small=True)

    cx = 1640
    brand = str(brand).strip()
    if brand:
        f = fit_promo(draw, brand, 1300, 120, 39)
        centered(draw, brand, cx, 167, f, RED)
    second = ' '.join(x.strip() for x in (variant, description) if str(x).strip())
    if second:
        f = fit_text(draw, second, 1280, 47, 23, 'regular')
        centered(draw, second, cx, 307, f, SOFT_RED)

    draw_price(draw, price, cx, 415, 1260, 288, 340)
    if old_price is not None:
        label = f'Ordinary price {formatted(old_price)}'
        f = fit_text(draw, label, 1150, 45, 23, 'regular')
        centered(draw, label, cx, 742, f, SOFT_RED)
    return canvas


def generate(sku, brand, variant, description, price, reference, manual_saving, template,
             background_mode, photo_zoom, image_upload, show_save):
    try:
        sku = str(sku).strip()
        if not re.fullmatch(r'[A-Za-z0-9_-]+', sku):
            raise ValueError('Enter a valid SKU (letters and numbers).')
        price = price_number(price)
        old_price = price_number(reference) if str(reference).strip() else None
        saving = None
        if show_save:
            saving = price_number(manual_saving) if str(manual_saving).strip() else (old_price-price if old_price is not None else None)
            if saving is not None and saving <= 0:
                saving = None
        image = load_image(sku, background_mode, image_upload)
        if template == 'A4 Poster':
            canvas = create_a4(image, brand, variant, description, price, old_price, saving, photo_zoom/100)
        else:
            canvas = create_shelf(image, brand, variant, description, price, old_price, saving, photo_zoom/100)
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S') + '_' + uuid.uuid4().hex[:5]
        tag = 'A4' if template == 'A4 Poster' else 'SpecialPrice'
        base = OUTPUTS / f'{sku}_{tag}_{stamp}'
        png = base.with_suffix('.png')
        pdf = base.with_suffix('.pdf')
        rgb = canvas.convert('RGB')
        rgb.save(png, dpi=(300, 300))
        rgb.save(pdf, format='PDF', resolution=300)
        return str(png), str(png), str(pdf), f'Created {template} for SKU {sku}. Saved PNG and PDF.'
    except Exception as exc:
        return None, None, None, f'Error: {exc}'


def save_uploaded(sku, uploaded):
    if not uploaded:
        return None, 'Choose a product photo first.'
    sku = str(sku).strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]+', sku):
        return None, 'Enter a valid SKU.'
    dest = IMAGES_DIR / f'{sku}.png'
    try:
        with Image.open(uploaded) as raw:
            im = ImageOps.exif_transpose(raw).convert('RGBA')
        im.save(dest)
        return str(dest), f'Saved photo to assets/products/{sku}.png.'
    except Exception as exc:
        return None, f'Error: {exc}'


# ---------- Input validation and compact interface ----------
# Keep v10 artwork and rendering functions unchanged.

FORM_CSS = """
/* Invalid fields are highlighted at their actual input, not in a status box. */
.field-invalid input,
.field-invalid textarea {
    border: 2px solid #D92D20 !important;
    box-shadow: 0 0 0 2px rgba(217, 45, 32, .12) !important;
}
.field-error { margin-top: -10px !important; }
.field-error p { color: #B42318 !important; font-size: 12px !important; margin: 0 !important; }
.form-section { margin-top: 6px !important; }
"""

VALID_FIELDS = ('sku', 'brand', 'price', 'reference', 'saving')


def field_update(has_error):
    return gr.update(elem_classes=['field-invalid'] if has_error else [])


def error_update(message):
    return gr.update(value=message, visible=bool(message))


def validate_form(sku_value, brand_value, price_value, reference_value,
                  saving_value, uploaded_photo, show_save_value):
    errors = {}
    sku_value = str(sku_value or '').strip()
    brand_value = str(brand_value or '').strip()
    reference_value = str(reference_value or '').strip()
    saving_value = str(saving_value or '').strip()

    if not sku_value:
        errors['sku'] = 'SKU is required.'
    elif not re.fullmatch(r'[A-Za-z0-9_-]+', sku_value):
        errors['sku'] = 'Use letters, numbers, underscores or hyphens only.'

    if not brand_value:
        errors['brand'] = 'Product name is required.'

    selling = None
    if not str(price_value or '').strip():
        errors['price'] = 'Special price is required.'
    else:
        try:
            selling = price_number(price_value)
        except ValueError:
            errors['price'] = 'Enter a valid price, e.g. 59.95.'

    ordinary = None
    if reference_value:
        try:
            ordinary = price_number(reference_value)
        except ValueError:
            errors['reference'] = 'Enter a valid ordinary price, e.g. 75.95.'

    manual = None
    if saving_value:
        try:
            manual = price_number(saving_value)
            if manual <= 0:
                errors['saving'] = 'Saving must be greater than zero.'
        except ValueError:
            errors['saving'] = 'Enter a valid Save amount, e.g. 16.'

    if show_save_value and not reference_value and not saving_value:
        errors['reference'] = 'Enter an ordinary price or a manual Save amount.'
        errors['saving'] = 'Or enter a manual Save amount here.'

    if show_save_value and selling is not None and ordinary is not None and not saving_value:
        if ordinary <= selling:
            errors['reference'] = 'Ordinary price must be higher than the special price to show Save.'

    if show_save_value and manual is not None and manual <= 0:
        errors['saving'] = 'Saving must be greater than zero.'

    if sku_value and not errors.get('sku') and not (uploaded_photo or find_image(sku_value)):
        errors['image'] = f'No image for {sku_value}. Upload a photo under Photo & advanced settings.'

    return errors


def generate_validated(sku_value, brand_value, variant_value, description_value,
                       price_value, reference_value, saving_value, template_value,
                       background_value, zoom_value, image_upload_value, show_save_value):
    errors = validate_form(
        sku_value, brand_value, price_value, reference_value,
        saving_value, image_upload_value, show_save_value
    )
    field_updates = [field_update(field in errors) for field in VALID_FIELDS]
    error_updates = [error_update(errors.get(field, '')) for field in VALID_FIELDS]
    image_error = error_update(errors.get('image', ''))

    if errors:
        message = f'Please correct {len(errors)} highlighted field(s) before generating.'
        return (None, None, None, message, *field_updates, *error_updates, image_error)

    preview_value, png_value, pdf_value, status_value = generate(
        sku_value, brand_value, variant_value, description_value,
        price_value, reference_value, saving_value, template_value,
        background_value, zoom_value, image_upload_value, show_save_value
    )
    return (preview_value, png_value, pdf_value, status_value,
            *field_updates, *error_updates, image_error)


def reset_error():
    return field_update(False), error_update('')


with gr.Blocks(title='Viking Tax Free Design Studio') as demo:
    gr.Markdown('# Viking Tax Free Design Studio')
    gr.Markdown('Create an A4 Poster or a Special Price label.')

    with gr.Row(equal_height=False):
        with gr.Column(scale=5, min_width=340):
            gr.Markdown('### Product details', elem_classes=['form-section'])
            template = gr.Radio(
                ['A4 Poster', 'Special Price'], value='A4 Poster',
                label='Design Format *'
            )
            with gr.Row():
                sku = gr.Textbox(label='SKU *', placeholder='1004', scale=3)
                load_button = gr.Button('Load Product', scale=2, variant='secondary')
            sku_error = gr.Markdown(visible=False, elem_classes=['field-error'])

            brand = gr.Textbox(label='Brand / Product Name *', placeholder='Glenmorangie')
            brand_error = gr.Markdown(visible=False, elem_classes=['field-error'])
            with gr.Row():
                variant = gr.Textbox(label='Variant / Flavour', placeholder='12 YO The Accord')
                description = gr.Textbox(label='Size / Description', placeholder='100 cl, 43%')

            gr.Markdown('### Pricing', elem_classes=['form-section'])
            with gr.Row():
                price = gr.Textbox(label='Special Price (€) *', placeholder='59.95')
                reference = gr.Textbox(label='Ordinary Price (€)', placeholder='75.95')
            with gr.Row():
                price_error = gr.Markdown(visible=False, elem_classes=['field-error'])
                reference_error = gr.Markdown(visible=False, elem_classes=['field-error'])
            show_save = gr.Checkbox(value=True, label='Show Save Circle')

            with gr.Accordion('Discount & Save settings', open=False):
                saving = gr.Textbox(
                    label='Manual Save Amount (€)',
                    placeholder='Optional; auto-calculated from ordinary price'
                )
                saving_error = gr.Markdown(visible=False, elem_classes=['field-error'])

            with gr.Accordion('Photo & advanced settings', open=False):
                image_upload = gr.Image(
                    type='filepath', sources=['upload'],
                    label='Upload a product photo if none is saved', height=170
                )
                save_photo = gr.Button('Save photo as SKU.png', variant='secondary')
                photo_zoom = gr.Slider(
                    80, 150, value=110, step=5,
                    label='Product Photo Size (%)'
                )
                background_mode = gr.Radio(
                    ['Keep Original', 'Remove Background (AI)'],
                    value='Keep Original', label='Background'
                )

            image_error = gr.Markdown(visible=False, elem_classes=['field-error'])
            generate_button = gr.Button('Generate Design', variant='primary')
            status = gr.Textbox(label='Status', interactive=False, max_lines=2)

        with gr.Column(scale=6, min_width=350):
            saved_photo = gr.Image(
                label='Product photo in assets/products', type='filepath',
                height=165, interactive=False
            )
            preview = gr.Image(
                label='Design Preview', type='filepath',
                height=540, interactive=False
            )
            with gr.Row():
                png_out = gr.File(label='Download PNG')
                pdf_out = gr.File(label='Download PDF')

    load_button.click(
        load_sku, inputs=[sku],
        outputs=[brand, variant, description, price, reference,
                 saving, saved_photo, status]
    )
    save_photo.click(
        save_uploaded, inputs=[sku, image_upload],
        outputs=[saved_photo, status]
    )

    # As soon as an invalid input is edited, its highlight and error disappear.
    for control, error_display in [
        (sku, sku_error), (brand, brand_error),
        (price, price_error), (reference, reference_error),
        (saving, saving_error)
    ]:
        control.input(
            reset_error, inputs=None,
            outputs=[control, error_display],
            trigger_mode='always_last'
        )
    image_upload.input(
        lambda: error_update(''), inputs=None, outputs=[image_error]
    )

    generate_button.click(
        generate_validated,
        inputs=[sku, brand, variant, description, price,
                reference, saving, template, background_mode,
                photo_zoom, image_upload, show_save],
        outputs=[preview, png_out, pdf_out, status,
                 sku, brand, price, reference, saving,
                 sku_error, brand_error, price_error,
                 reference_error, saving_error, image_error]
    )


if __name__ == '__main__':
    demo.launch(server_name='127.0.0.1', server_port=7860, css=FORM_CSS)
