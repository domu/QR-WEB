from io import BytesIO
import json
import math
import re
from urllib.parse import quote, urlencode, urlsplit
from urllib.error import URLError

import qrcode
import streamlit as st
from PIL import Image, ImageColor, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError
from PIL.PngImagePlugin import PngInfo
from qrcode.image.styles.moduledrawers import (
    CircleModuleDrawer,
    GappedSquareModuleDrawer,
    RoundedModuleDrawer,
    SquareModuleDrawer,
)
from qrcode.image.styledpil import StyledPilImage
from qrcode.image.styles.colormasks import SolidFillColorMask

from app_settings import APP_VERSION, AUTHOR_URL
from qr_location import MAP_WIDGET_KEY, location_map, search_locations
from qr_storage import save_qr

QR_TYPES = [
    "Testo semplice",
    "URL",
    "vCard",
    "Credenziali Wi-Fi",
    "Comando per pagamento",
    "Identificativo",
    "Email",
    "SMS",
    "Telefono",
    "Posizione geografica",
]
MODULE_DRAWERS = {
    "Quadrati": SquareModuleDrawer,
    "Angoli arrotondati": RoundedModuleDrawer,
    "Cerchi": CircleModuleDrawer,
    "Quadrati distanziati": GappedSquareModuleDrawer,
}


def escape_wifi(value):
    return re.sub(r"([\\;,:])", r"\\\1", value)


def escape_vcard(value):
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r", "")
        .replace("\n", "\\n")
    )


def build_payload(qr_type, values):
    if qr_type == "Testo semplice":
        return values["text"]
    if qr_type == "URL":
        address = values["url"].strip()
        parsed = urlsplit(address)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("Inserisci un URL completo che inizi con http:// o https://.")
        return address
    if qr_type == "vCard":
        first_name = values["first_name"].strip()
        last_name = values["last_name"].strip()
        if not first_name and not last_name:
            raise ValueError("Inserisci almeno il nome o il cognome del contatto.")
        full_name = " ".join(part for part in (first_name, last_name) if part)
        lines = [
            "BEGIN:VCARD",
            "VERSION:3.0",
            f"N:{escape_vcard(last_name)};{escape_vcard(first_name)};;;",
            f"FN:{escape_vcard(full_name)}",
        ]
        for key, prefix in (
            ("organization", "ORG"),
            ("phone", "TEL;TYPE=CELL"),
            ("email", "EMAIL"),
            ("website", "URL"),
        ):
            value = values[key].strip()
            if value:
                lines.append(f"{prefix}:{escape_vcard(value)}")
        lines.append("END:VCARD")
        return "\r\n".join(lines)
    if qr_type == "Credenziali Wi-Fi":
        ssid = values["ssid"]
        if not ssid:
            raise ValueError("Inserisci il nome della rete Wi-Fi (SSID).")
        encryption = values["encryption"]
        password = values["wifi_password"]
        if encryption != "nopass" and not password:
            raise ValueError("Inserisci la password della rete Wi-Fi.")
        hidden = "true" if values["hidden_network"] else "false"
        return (
            f"WIFI:T:{encryption};S:{escape_wifi(ssid)};"
            f"P:{escape_wifi(password)};H:{hidden};;"
        )
    if qr_type == "Comando per pagamento":
        payment = values["payment"].strip()
        if not payment:
            raise ValueError("Inserisci l'URI o il link di pagamento fornito dal servizio.")
        return payment
    if qr_type == "Identificativo":
        identifier = values["identifier"].strip()
        if not identifier:
            raise ValueError("Inserisci un identificativo.")
        return identifier
    if qr_type == "Email":
        address = values["email"].strip()
        if not address:
            raise ValueError("Inserisci l'indirizzo email.")
        query = urlencode(
            {key: values[key] for key in ("subject", "body") if values[key]}
        )
        return f"mailto:{address}" + (f"?{query}" if query else "")
    if qr_type == "SMS":
        phone = values["sms_phone"].strip()
        if not phone:
            raise ValueError("Inserisci il numero di telefono.")
        message = values["sms_message"].strip()
        phone_uri = quote(phone, safe="+-().")
        return f"sms:{phone_uri}" + (f"?body={quote(message)}" if message else "")
    if qr_type == "Telefono":
        phone = values["phone_number"].strip()
        if not phone:
            raise ValueError("Inserisci il numero di telefono.")
        return f"tel:{quote(phone, safe='+-().')}"
    if qr_type == "Posizione geografica":
        try:
            latitude = float(values["latitude"])
            longitude = float(values["longitude"])
        except ValueError as exc:
            raise ValueError("Latitudine e longitudine devono essere numeri.") from exc
        if (
            not math.isfinite(latitude)
            or not math.isfinite(longitude)
            or not -90 <= latitude <= 90
            or not -180 <= longitude <= 180
        ):
            raise ValueError("Coordinate fuori intervallo: latitudine ±90°, longitudine ±180°.")
        return f"geo:{latitude},{longitude}"
    raise ValueError("Tipo di QR code non supportato.")


def contrast_ratio(foreground, background):
    def luminance(color):
        channels = [int(color[index : index + 2], 16) / 255 for index in (1, 3, 5)]
        linear = [
            channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
            for channel in channels
        ]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    light, dark = sorted((luminance(foreground), luminance(background)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def add_frame(image, frame_style, frame_color, background, label, label_background, dpi, frame_image):
    if frame_style == "Nessuna":
        return image

    width, height = image.size
    margin = max(12, round(dpi * 0.2))
    line_width = max(2, round(dpi / 100))
    label_height = round(dpi * 0.5) if frame_style == "Cornice con etichetta" else 0
    framed = Image.new(
        "RGB",
        (width + margin * 2, height + margin * 2 + label_height),
        background,
    )
    if frame_image:
        artwork = ImageOps.fit(
            frame_image,
            framed.size,
            method=Image.Resampling.LANCZOS,
        )
        framed.paste(artwork, (0, 0), artwork if artwork.mode == "RGBA" else None)
    framed.paste(image, (margin, margin))
    draw = ImageDraw.Draw(framed)
    outer_bounds = (line_width, line_width, framed.width - line_width - 1, framed.height - line_width - 1)
    qr_frame_bounds = (
        margin - line_width,
        margin - line_width,
        margin + width + line_width - 1,
        margin + height + line_width - 1,
    )

    if frame_style == "Cornice arrotondata":
        draw.rounded_rectangle(
            outer_bounds,
            radius=max(12, round(dpi * 0.12)),
            outline=frame_color,
            width=line_width,
        )
    else:
        if label_height:
            label_top = qr_frame_bounds[3] + 1
            draw.rectangle(qr_frame_bounds, outline=frame_color, width=line_width)
            draw.rectangle(
                (
                    qr_frame_bounds[0],
                    label_top,
                    qr_frame_bounds[2],
                    label_top + label_height - 1,
                ),
                fill=label_background,
            )
            text_color = (
                "#000000"
                if contrast_ratio("#000000", label_background)
                >= contrast_ratio("#FFFFFF", label_background)
                else "#FFFFFF"
            )
            font_size = max(12, round(dpi * 0.055))
            font = None
            for font_name in ("DejaVuSans.ttf", "arial.ttf"):
                try:
                    font = ImageFont.truetype(font_name, font_size)
                    break
                except OSError:
                    continue
            if font is None:
                font = ImageFont.load_default()
            max_text_width = width * 0.9
            while font_size > 10 and draw.textbbox((0, 0), label, font=font)[2] > max_text_width:
                font_size -= 1
                for font_name in ("DejaVuSans.ttf", "arial.ttf"):
                    try:
                        font = ImageFont.truetype(font_name, font_size)
                        break
                    except OSError:
                        continue
            draw.text(
                (
                    (qr_frame_bounds[0] + qr_frame_bounds[2]) / 2,
                    label_top + label_height / 2,
                ),
                label,
                fill=text_color,
                font=font,
                anchor="mm",
            )
        draw.rectangle(outer_bounds, outline=frame_color, width=line_width)
    return framed


def make_png(
    payload,
    name,
    notes,
    qr_type,
    module_shape,
    frame_style,
    qr_color,
    background,
    size_mm,
    dpi,
    label_background,
    frame_image_bytes,
):
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_H,
        box_size=10,
        border=4,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    target_size = round(size_mm * dpi / 25.4)
    module_count = qr.modules_count + 2 * qr.border
    minimum_size = module_count * 4
    if target_size < minimum_size:
        minimum_mm = math.ceil(minimum_size * 25.4 / dpi)
        raise ValueError(
            f"Per mantenere il QR leggibile a {dpi} DPI, con questi dati "
            f"la dimensione minima è {minimum_mm} mm."
        )
    image = qr.make_image(
        image_factory=StyledPilImage,
        module_drawer=MODULE_DRAWERS[module_shape](),
        color_mask=SolidFillColorMask(
            front_color=ImageColor.getrgb(qr_color),
            back_color=ImageColor.getrgb(background),
        ),
    ).convert("RGB")
    image = image.resize((target_size, target_size), Image.Resampling.NEAREST)

    frame_image = None
    if frame_image_bytes:
        try:
            with Image.open(BytesIO(frame_image_bytes)) as uploaded_image:
                if uploaded_image.width * uploaded_image.height > 25_000_000:
                    raise ValueError("L'immagine della cornice non può superare 25 megapixel.")
                frame_image = uploaded_image.convert("RGBA")
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
            raise ValueError("Il file caricato non è un'immagine valida o non può essere letto.") from exc

    image = add_frame(
        image,
        frame_style,
        qr_color,
        background,
        name,
        label_background,
        dpi,
        frame_image,
    )

    metadata = PngInfo()
    metadata.add_text("Title", name)
    metadata.add_text("Description", notes)
    metadata.add_text("QR type", qr_type)
    metadata.add_text("QR payload", payload)
    metadata.add_text("QR size (mm)", str(size_mm))
    metadata.add_text("QR resolution (DPI)", str(dpi))
    buffer = BytesIO()
    image.save(buffer, format="PNG", pnginfo=metadata, dpi=(dpi, dpi))
    return buffer.getvalue()


def update_location_from_map():
    location = st.session_state.get(MAP_WIDGET_KEY, {}).get("location")
    if not location:
        return
    try:
        latitude = float(location["lat"])
        longitude = float(location["lon"])
    except (KeyError, TypeError, ValueError) as exc:
        st.session_state["location_picker_error"] = (
            f"La mappa ha restituito coordinate non valide: {exc}"
        )
        return
    if (
        not math.isfinite(latitude)
        or not math.isfinite(longitude)
        or not -90 <= latitude <= 90
        or not -180 <= longitude <= 180
    ):
        st.session_state["location_picker_error"] = (
            "La mappa ha restituito coordinate fuori intervallo."
        )
        return
    selected = {
        "lat": latitude,
        "lon": longitude,
        "name": str(location.get("label") or "Posizione selezionata"),
    }
    st.session_state["qr_latitude"] = f"{latitude:.6f}"
    st.session_state["qr_longitude"] = f"{longitude:.6f}"
    st.session_state["location_center"] = {"lat": latitude, "lon": longitude}
    st.session_state["location_selection"] = selected


st.title("Generatore di QR code")
st.caption("Crea, personalizza e conserva i tuoi codici QR.")

qr_type = st.selectbox("Tipo di QR code", QR_TYPES)
if qr_type == "Comando per pagamento":
    st.caption("Inserisci il link o l'URI di pagamento generato dal tuo servizio: non esiste un formato universale.")

if qr_type == "Posizione geografica":
    st.subheader("Scegli una posizione")
    st.caption(
        "Cerca un indirizzo oppure clicca sulla mappa. La ricerca invia il testo "
        "a OpenStreetMap Nominatim; le mappe caricano le tessere da OpenStreetMap."
    )
    with st.form("location_search"):
        location_query = st.text_input(
            "Cerca un luogo o un indirizzo",
            placeholder="Es. Duomo di Milano",
            max_chars=200,
        )
        search_submitted = st.form_submit_button("Cerca sulla mappa")

    if search_submitted:
        st.session_state["location_search_results"] = []
        if not location_query.strip():
            st.error("Inserisci un luogo o un indirizzo da cercare.")
        else:
            try:
                results = search_locations(location_query.strip())
            except (URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
                st.error(f"Ricerca del luogo non riuscita: {exc}")
            else:
                st.session_state["location_search_results"] = results
                if results:
                    st.session_state["location_search_result"] = 0
                    st.session_state["location_center"] = {
                        "lat": results[0]["lat"],
                        "lon": results[0]["lon"],
                    }
                else:
                    st.info("Nessun luogo trovato. Prova con un indirizzo più specifico.")

    search_results = st.session_state.get("location_search_results", [])
    if search_results:
        result_index = st.selectbox(
            "Risultati della ricerca",
            options=range(len(search_results)),
            format_func=lambda index: search_results[index]["name"],
            key="location_search_result",
        )
        if st.button("Usa il luogo selezionato"):
            result = search_results[result_index]
            selected = {
                "lat": result["lat"],
                "lon": result["lon"],
                "name": result["name"],
            }
            st.session_state["qr_latitude"] = f"{result['lat']:.6f}"
            st.session_state["qr_longitude"] = f"{result['lon']:.6f}"
            st.session_state["location_center"] = {
                "lat": result["lat"],
                "lon": result["lon"],
            }
            st.session_state["location_selection"] = selected

    if "location_picker_error" in st.session_state:
        st.error(st.session_state.pop("location_picker_error"))
    map_center = st.session_state.get("location_center", {"lat": 42.5, "lon": 12.5})
    st.caption("Selezione diretta: clicca un punto sulla mappa; puoi trascinare e usare i controlli zoom.")
    location_map(
        center=map_center,
        results=search_results,
        selected=st.session_state.get("location_selection"),
        on_location_change=update_location_from_map,
    )

with st.form("qr_generator"):
    values = {}
    if qr_type == "Testo semplice":
        values["text"] = st.text_area("Testo da codificare")
    elif qr_type == "URL":
        values["url"] = st.text_input("Indirizzo web", placeholder="https://esempio.it")
    elif qr_type == "vCard":
        values["first_name"] = st.text_input("Nome")
        values["last_name"] = st.text_input("Cognome")
        values["organization"] = st.text_input("Organizzazione (facoltativa)")
        values["phone"] = st.text_input("Telefono (facoltativo)")
        values["email"] = st.text_input("Email (facoltativa)")
        values["website"] = st.text_input("Sito web (facoltativo)")
    elif qr_type == "Credenziali Wi-Fi":
        values["ssid"] = st.text_input("Nome della rete (SSID)")
        values["encryption"] = st.selectbox(
            "Sicurezza della rete",
            options=["WPA", "WEP", "nopass"],
            format_func=lambda value: "Nessuna" if value == "nopass" else value,
        )
        values["wifi_password"] = st.text_input("Password", type="password")
        values["hidden_network"] = st.checkbox("Rete nascosta")
    elif qr_type == "Comando per pagamento":
        values["payment"] = st.text_area("URI o link di pagamento")
    elif qr_type == "Identificativo":
        values["identifier"] = st.text_input("Codice o identificativo")
    elif qr_type == "Email":
        values["email"] = st.text_input("Indirizzo email")
        values["subject"] = st.text_input("Oggetto (facoltativo)")
        values["body"] = st.text_area("Messaggio (facoltativo)")
    elif qr_type == "SMS":
        values["sms_phone"] = st.text_input("Numero di telefono")
        values["sms_message"] = st.text_area("Messaggio (facoltativo)")
    elif qr_type == "Telefono":
        values["phone_number"] = st.text_input("Numero di telefono")
    elif qr_type == "Posizione geografica":
        values["latitude"] = st.text_input(
            "Latitudine",
            placeholder="45.4642",
            key="qr_latitude",
        )
        values["longitude"] = st.text_input(
            "Longitudine",
            placeholder="9.1900",
            key="qr_longitude",
        )

    st.subheader("Aspetto")
    color_col, background_col = st.columns(2)
    with color_col:
        qr_color = st.color_picker("Colore dei moduli", "#000000")
    with background_col:
        background_color = st.color_picker("Colore di sfondo", "#FFFFFF")
    shape_col, frame_col = st.columns(2)
    with shape_col:
        module_shape = st.selectbox("Forma dei moduli", list(MODULE_DRAWERS))
    with frame_col:
        frame_style = st.selectbox(
            "Cornice",
            ["Nessuna", "Bordo semplice", "Cornice arrotondata", "Cornice con etichetta"],
        )
    label_background = st.color_picker("Colore di sfondo dell'etichetta", "#E8E8E8")
    frame_image_upload = st.file_uploader(
        "Immagine decorativa per la cornice (facoltativa)",
        type=["png", "jpg", "jpeg", "webp"],
        max_upload_size=10,
        help="Seleziona una cornice per usare l'immagine come sfondo. La zona sotto il QR e l'etichetta resta leggibile.",
    )
    size_mm = st.number_input(
        "Dimensione del QR (mm, senza cornice)",
        min_value=20,
        max_value=300,
        value=50,
        step=5,
    )
    dpi = st.selectbox(
        "Risoluzione PNG (DPI)",
        options=[150, 300, 600],
        index=1,
        help="300 DPI è consigliato per la stampa. La cornice aumenta le dimensioni totali dell'immagine.",
    )
    name = st.text_input("Nome del QR code")
    notes = st.text_area("Note (facoltative)")
    submitted = st.form_submit_button("Genera QR code", type="primary")

if submitted:
    st.session_state.pop("generated_qr", None)
    st.session_state.pop("saved_qr_id", None)
    try:
        payload = build_payload(qr_type, values)
        if not payload.strip():
            raise ValueError("Inserisci i dati da codificare.")
        if not name.strip():
            raise ValueError("Assegna un nome al QR code.")
        if contrast_ratio(qr_color, background_color) < 4.5:
            st.warning("Il contrasto tra moduli e sfondo è basso: il QR potrebbe risultare difficile da scansionare.")
        png = make_png(
            payload,
            name.strip(),
            notes.strip(),
            qr_type,
            module_shape,
            frame_style,
            qr_color,
            background_color,
            size_mm,
            dpi,
            label_background,
            frame_image_upload.getvalue() if frame_image_upload else None,
        )
        st.session_state["generated_qr"] = {
            "name": name.strip(),
            "notes": notes.strip(),
            "qr_type": qr_type,
            "payload": payload,
            "png": png,
        }
    except ValueError as exc:
        st.error(str(exc))
    except qrcode.exceptions.DataOverflowError:
        st.error("I dati inseriti sono troppo lunghi per un singolo QR code.")

generated_qr = st.session_state.get("generated_qr")
if generated_qr:
    st.image(
        generated_qr["png"],
        caption=f"Anteprima: {generated_qr['name']}",
        alt=f"QR code per {generated_qr['name']}",
        width="content",
    )
    filename = re.sub(r"[^\w.-]+", "_", generated_qr["name"], flags=re.UNICODE).strip("._")
    st.download_button(
        "Scarica PNG",
        data=generated_qr["png"],
        file_name=f"{filename or 'qr_code'}.png",
        mime="image/png",
    )
    if "saved_qr_id" not in st.session_state:
        if st.button("Salva nella galleria", type="primary"):
            st.session_state["saved_qr_id"] = save_qr(generated_qr)
            st.rerun()
    else:
        st.success(f"QR code salvato nella galleria (#{st.session_state['saved_qr_id']}).")

st.caption(f"Versione {APP_VERSION} · © [Davide Pedretti Biagioni]({AUTHOR_URL})")
