import json
import math
import threading
import time
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import streamlit as st

from app_settings import APP_VERSION, AUTHOR_URL


MAP_WIDGET_KEY = "qr_location_map"
_NOMINATIM_LOCK = threading.Lock()
_LAST_NOMINATIM_REQUEST = 0.0

_MAP_COMPONENT = st.components.v2.component(
    "qr_location_picker",
    html="""
<div class="qr-location-map">
  <div class="qr-map-viewport">
    <div class="qr-map-tiles"></div>
    <div class="qr-map-markers"></div>
  </div>
  <div class="qr-map-zoom">
    <button class="qr-map-zoom-in" type="button" aria-label="Ingrandisci la mappa">+</button>
    <button class="qr-map-zoom-out" type="button" aria-label="Riduci la mappa">−</button>
  </div>
  <div class="qr-map-help">Clicca sulla mappa per scegliere un punto; trascina per spostarti.</div>
  <a class="qr-map-attribution" href="https://www.openstreetmap.org/copyright"
     target="_blank" rel="noopener noreferrer">© OpenStreetMap contributors</a>
</div>
""",
    css="""
.qr-location-map {
  position: relative;
  width: 100%;
  height: 410px;
  overflow: hidden;
  border: 1px solid #aeb6bf;
  border-radius: 8px;
  background: #e8edf0;
  font-family: sans-serif;
}
.qr-map-viewport, .qr-map-tiles, .qr-map-markers {
  position: absolute;
  inset: 0;
  overflow: hidden;
}
.qr-map-viewport { cursor: grab; touch-action: none; }
.qr-map-viewport:active { cursor: grabbing; }
.qr-map-tiles img {
  position: absolute;
  width: 256px;
  height: 256px;
  max-width: none;
  user-select: none;
  pointer-events: none;
}
.qr-map-markers { pointer-events: none; }
.qr-map-marker {
  position: absolute;
  transform: translate(-50%, -100%);
  width: 30px;
  height: 36px;
  padding: 0;
  border: 0;
  background: transparent;
  color: #c62828;
  font-size: 32px;
  line-height: 32px;
  text-shadow: 0 1px 3px #fff, 1px 0 3px #fff, -1px 0 3px #fff;
  cursor: pointer;
  pointer-events: auto;
}
.qr-map-marker.qr-map-selected { color: #174ea6; font-size: 38px; }
.qr-map-zoom {
  position: absolute;
  top: 12px;
  right: 12px;
  display: grid;
  gap: 4px;
}
.qr-map-zoom button {
  width: 36px;
  height: 36px;
  border: 1px solid #777;
  border-radius: 4px;
  background: #fff;
  color: #222;
  font-size: 22px;
  cursor: pointer;
}
.qr-map-help {
  position: absolute;
  left: 10px;
  bottom: 28px;
  padding: 5px 8px;
  border-radius: 4px;
  background: rgb(255 255 255 / 90%);
  color: #222;
  font-size: 12px;
  pointer-events: none;
}
.qr-map-attribution {
  position: absolute;
  right: 0;
  bottom: 0;
  padding: 3px 6px;
  background: rgb(255 255 255 / 90%);
  color: #1769aa;
  font-size: 11px;
  text-decoration: none;
}
""",
    js="""
const mapViews = new WeakMap();
const TILE_SIZE = 256;
const MAX_LATITUDE = 85.05112878;

function project(lat, lon, zoom) {
  const scale = TILE_SIZE * 2 ** zoom;
  const clampedLat = Math.max(-MAX_LATITUDE, Math.min(MAX_LATITUDE, lat));
  const sin = Math.sin((clampedLat * Math.PI) / 180);
  return {
    x: ((lon + 180) / 360) * scale,
    y: (0.5 - Math.log((1 + sin) / (1 - sin)) / (4 * Math.PI)) * scale,
  };
}

function unproject(x, y, zoom) {
  const scale = TILE_SIZE * 2 ** zoom;
  return {
    lat: (Math.atan(Math.sinh(Math.PI * (1 - (2 * y) / scale))) * 180) / Math.PI,
    lon: (x / scale) * 360 - 180,
  };
}

export default function(component) {
  const { parentElement, data, setStateValue } = component;
  const root = parentElement.querySelector(".qr-location-map");
  if (!root) return;

  let view = mapViews.get(root);
  if (!view) {
    view = {
      center: data.center,
      zoom: 5,
      centerKey: "",
      selected: null,
      results: [],
    };
    const viewport = root.querySelector(".qr-map-viewport");
    const tileLayer = root.querySelector(".qr-map-tiles");
    const markerLayer = root.querySelector(".qr-map-markers");

    view.render = () => {
      const width = viewport.clientWidth;
      const height = viewport.clientHeight;
      if (!width || !height) return;
      const centerPoint = project(view.center.lat, view.center.lon, view.zoom);
      const left = centerPoint.x - width / 2;
      const top = centerPoint.y - height / 2;
      const minTileX = Math.floor(left / TILE_SIZE);
      const maxTileX = Math.floor((left + width) / TILE_SIZE);
      const minTileY = Math.floor(top / TILE_SIZE);
      const maxTileY = Math.floor((top + height) / TILE_SIZE);
      const tileCount = 2 ** view.zoom;

      tileLayer.replaceChildren();
      for (let tileY = minTileY; tileY <= maxTileY; tileY += 1) {
        if (tileY < 0 || tileY >= tileCount) continue;
        for (let tileX = minTileX; tileX <= maxTileX; tileX += 1) {
          const img = document.createElement("img");
          const wrappedX = ((tileX % tileCount) + tileCount) % tileCount;
          img.src = `https://tile.openstreetmap.org/${view.zoom}/${wrappedX}/${tileY}.png`;
          img.alt = "";
          img.draggable = false;
          img.style.left = `${tileX * TILE_SIZE - left}px`;
          img.style.top = `${tileY * TILE_SIZE - top}px`;
          tileLayer.appendChild(img);
        }
      }

      markerLayer.replaceChildren();
      const addMarker = (point, selected, index) => {
        const markerPoint = project(point.lat, point.lon, view.zoom);
        const x = markerPoint.x - left;
        const y = markerPoint.y - top;
        if (x < -40 || x > width + 40 || y < -45 || y > height + 10) return;
        const marker = document.createElement("button");
        marker.type = "button";
        marker.className = selected ? "qr-map-marker qr-map-selected" : "qr-map-marker";
        marker.textContent = "●";
        marker.title = point.name || point.label || "Seleziona questa posizione";
        marker.setAttribute("aria-label", marker.title);
        marker.style.left = `${x}px`;
        marker.style.top = `${y}px`;
        marker.onclick = event => {
          event.stopPropagation();
          const location = {
            lat: point.lat,
            lon: point.lon,
            label: point.name || point.label || "Posizione selezionata",
          };
          view.selected = location;
          view.center = { lat: location.lat, lon: location.lon };
          view.centerKey = `${location.lat},${location.lon}`;
          view.render();
          setStateValue("location", location);
        };
        markerLayer.appendChild(marker);
      };
      view.results.forEach((point, index) => addMarker(point, false, index));
      if (view.selected) addMarker(view.selected, true, -1);
    };

    let pointerStart = null;
    viewport.addEventListener("pointerdown", event => {
      pointerStart = {
        x: event.clientX,
        y: event.clientY,
        center: project(view.center.lat, view.center.lon, view.zoom),
      };
      viewport.setPointerCapture(event.pointerId);
    });
    viewport.addEventListener("pointerup", event => {
      if (!pointerStart) return;
      const start = pointerStart;
      pointerStart = null;
      const dx = event.clientX - start.x;
      const dy = event.clientY - start.y;
      if (Math.hypot(dx, dy) > 5) {
        view.center = unproject(start.center.x - dx, start.center.y - dy, view.zoom);
        view.centerKey = `${view.center.lat},${view.center.lon}`;
        view.render();
        return;
      }
      const bounds = viewport.getBoundingClientRect();
      const point = unproject(
        start.center.x + event.clientX - bounds.left - bounds.width / 2,
        start.center.y + event.clientY - bounds.top - bounds.height / 2,
        view.zoom,
      );
      const location = { ...point, label: "Posizione selezionata" };
      view.selected = location;
      view.render();
      setStateValue("location", location);
    });
    viewport.addEventListener("pointercancel", () => { pointerStart = null; });
    root.querySelector(".qr-map-zoom-in").onclick = () => {
      view.zoom = Math.min(19, view.zoom + 1);
      view.render();
    };
    root.querySelector(".qr-map-zoom-out").onclick = () => {
      view.zoom = Math.max(2, view.zoom - 1);
      view.render();
    };
    viewport.addEventListener("wheel", event => {
      event.preventDefault();
      view.zoom = Math.max(2, Math.min(19, view.zoom + (event.deltaY < 0 ? 1 : -1)));
      view.render();
    }, { passive: false });
    window.addEventListener("resize", view.render);
    mapViews.set(root, view);
  }

  const center = data.center || { lat: 42.5, lon: 12.5 };
  const requestedCenterKey = `${center.lat},${center.lon}`;
  if (view.centerKey !== requestedCenterKey) {
    view.center = center;
    view.centerKey = requestedCenterKey;
  }
  view.selected = data.selected || null;
  view.results = data.results || [];
  view.render();
}
""",
)


@st.cache_data(ttl=86400, max_entries=128)
def search_locations(query):
    global _LAST_NOMINATIM_REQUEST

    parameters = urlencode({"q": query, "format": "jsonv2", "limit": 5})
    request = Request(
        f"https://nominatim.openstreetmap.org/search?{parameters}",
        headers={
            "User-Agent": f"QR-WEB/{APP_VERSION} ({AUTHOR_URL})",
            "Accept-Language": "it",
        },
    )
    with _NOMINATIM_LOCK:
        wait_seconds = 1.1 - (time.monotonic() - _LAST_NOMINATIM_REQUEST)
        if wait_seconds > 0:
            time.sleep(wait_seconds)
        try:
            with urlopen(request, timeout=10) as response:
                results = json.loads(response.read().decode("utf-8"))
        finally:
            _LAST_NOMINATIM_REQUEST = time.monotonic()

    if not isinstance(results, list):
        raise ValueError("Il servizio di ricerca ha restituito una risposta non valida.")

    locations = []
    for result in results:
        try:
            latitude = float(result["lat"])
            longitude = float(result["lon"])
            name = str(result["display_name"]).strip()
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Il servizio ha restituito un luogo con coordinate non valide.") from exc
        if (
            not math.isfinite(latitude)
            or not math.isfinite(longitude)
            or not -90 <= latitude <= 90
            or not -180 <= longitude <= 180
            or not name
        ):
            raise ValueError("Il servizio ha restituito un luogo con coordinate non valide.")
        locations.append({"lat": latitude, "lon": longitude, "name": name})
    return locations


def location_map(center, results, selected, on_location_change):
    return _MAP_COMPONENT(
        key=MAP_WIDGET_KEY,
        data={
            "center": center,
            "results": results,
            "selected": selected,
        },
        on_location_change=on_location_change,
    )
