const form = document.querySelector("#plan-form");
const results = document.querySelector("#results");
const planContent = document.querySelector("#plan-content");
const errorMessage = document.querySelector("#error-message");
const planButton = document.querySelector("#plan-button");
const currencyFormatters = {};
let tripMap;
let tripMapRoute;

function localDate(daysFromToday = 0) {
  const date = new Date();
  date.setDate(date.getDate() + daysFromToday);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

document.querySelector("#start-date").value = localDate(7);
document.querySelector("#end-date").value = localDate(10);
document.querySelector("#start-date").min = localDate(0);
document.querySelector("#end-date").min = localDate(0);

const transportSelect = document.querySelector("#transport-mode");
function setTransportMode(mode) {
  transportSelect.value = mode;
  document.querySelectorAll(".transport-tab").forEach((tab) => {
    const active = tab.dataset.mode === mode;
    tab.classList.toggle("active", active);
    tab.setAttribute("aria-pressed", String(active));
  });
}

document.querySelectorAll(".transport-tab").forEach((tab) => {
  tab.addEventListener("click", () => setTransportMode(tab.dataset.mode));
});
transportSelect.addEventListener("change", () => setTransportMode(transportSelect.value));
setTransportMode(transportSelect.value);

document.querySelectorAll("[data-scroll-to]").forEach((button) => {
  button.addEventListener("click", () => {
    document.querySelector(`#${button.dataset.scrollTo}`)?.scrollIntoView({ behavior: "smooth" });
  });
});

document.querySelectorAll(".side-link").forEach((link) => {
  link.addEventListener("click", () => {
    document.querySelectorAll(".side-link").forEach((item) => item.classList.toggle("active", item === link));
  });
});

const selectedLocations = {
  origin: {
    name: "Bhopal",
    lat: 23.2599,
    lon: 77.4126,
    country: "India",
    admin1: "Madhya Pradesh",
    timezone: "Asia/Kolkata",
    source: "open_meteo_geocoding",
  },
  destination: {
    name: "Manali",
    lat: 32.2396,
    lon: 77.1887,
    country: "India",
    admin1: "Himachal Pradesh",
    timezone: "Asia/Kolkata",
    source: "open_meteo_geocoding",
  },
};

function attachLocationSearch(fieldName) {
  const input = document.querySelector(`#${fieldName}`);
  const suggestions = document.querySelector(`#${fieldName}-suggestions`);
  let searchTimer;
  let activeSearch;

  input.addEventListener("input", () => {
    selectedLocations[fieldName] = null;
    renderLocationPreview();
    clearTimeout(searchTimer);
    if (activeSearch) activeSearch.abort();
    const query = input.value.trim();
    if (query.length < 2) {
      suggestions.classList.add("hidden");
      return;
    }
    searchTimer = setTimeout(() => searchLocations(query), 300);
  });

  async function searchLocations(query) {
    activeSearch = new AbortController();
    try {
      const response = await fetch(`/api/destinations/search?query=${encodeURIComponent(query)}`, {
        signal: activeSearch.signal,
      });
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || "Search is temporarily unavailable.");
      if (input.value.trim() !== query) return;
      suggestions.innerHTML = payload.results.map((place, index) => {
        const details = [place.country, place.timezone].filter(Boolean).join(" · ") || "Location";
        return `<button class="suggestion-option" type="button" role="option" data-index="${index}">
          <span class="suggestion-pin">⌖</span>
          <span><strong>${escapeHtml(place.name)}</strong><small>${escapeHtml(details)}</small></span>
        </button>`;
      }).join("");
      suggestions.classList.toggle("hidden", payload.results.length === 0);
      suggestions.querySelectorAll(".suggestion-option").forEach((option) => {
        option.addEventListener("mousedown", (event) => event.preventDefault());
        option.addEventListener("click", () => {
          selectedLocations[fieldName] = payload.results[Number(option.dataset.index)];
          input.value = selectedLocations[fieldName].name;
          suggestions.classList.add("hidden");
          renderLocationPreview();
        });
      });
    } catch (error) {
      if (error.name === "AbortError") return;
      suggestions.innerHTML = `<div class="suggestion-message">${escapeHtml(error.message)}</div>`;
      suggestions.classList.remove("hidden");
    }
  }

  input.addEventListener("blur", () => {
    setTimeout(() => suggestions.classList.add("hidden"), 150);
  });
}

attachLocationSearch("origin");
attachLocationSearch("destination");
renderLocationPreview();

document.querySelector("#start-date").addEventListener("change", (event) => {
  const endDate = document.querySelector("#end-date");
  endDate.min = event.target.value;
  if (endDate.value < event.target.value) endDate.value = event.target.value;
});

document.querySelectorAll(".destination-tile").forEach((tile) => {
  tile.addEventListener("click", () => {
    document.querySelector("#destination").value = tile.dataset.destination;
    selectedLocations.destination = null;
    renderLocationPreview();
    document.querySelector("#planner").scrollIntoView({ behavior: "smooth" });
    document.querySelector("#destination").focus({ preventScroll: true });
  });
});

document.querySelector("#new-plan").addEventListener("click", () => {
  document.querySelector("#planner").scrollIntoView({ behavior: "smooth" });
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const formData = new FormData(form);
  const request = Object.fromEntries(formData.entries());
  request.travelers = Number(request.travelers);
  for (const fieldName of ["origin", "destination"]) {
    const selected = selectedLocations[fieldName];
    if (!selected || selected.name !== request[fieldName]) continue;
    const prefix = fieldName === "origin" ? "origin_" : "";
    const sourceField = fieldName === "origin" ? "origin_source" : "location_source";
    Object.assign(request, {
      [`${prefix}latitude`]: selected.lat,
      [`${prefix}longitude`]: selected.lon,
      [`${prefix}country`]: selected.country,
      [`${prefix}region`]: selected.admin1,
      [`${prefix}timezone`]: selected.timezone,
      [sourceField]: selected.source,
    });
  }
  planButton.disabled = true;
  planButton.querySelector("span:first-child").textContent = "Putting it together…";
  results.classList.remove("hidden");
  errorMessage.classList.add("hidden");
  planContent.classList.add("hidden");
  results.scrollIntoView({ behavior: "smooth", block: "start" });

  try {
    const response = await fetch("/api/trips/plan", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(request),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "We couldn't make this plan. Please try again.");
    renderPlan(payload);
    planContent.classList.remove("hidden");
  } catch (error) {
    errorMessage.textContent = error.message || "The planner couldn't connect. Check that the API is running and try again.";
    errorMessage.classList.remove("hidden");
  } finally {
    planButton.disabled = false;
    planButton.querySelector("span:first-child").textContent = "Build my trip";
  }
});

function money(amount, currency) {
  try {
    if (!currencyFormatters[currency]) {
      currencyFormatters[currency] = new Intl.NumberFormat(undefined, {
        style: "currency",
        currency,
        maximumFractionDigits: 0,
      });
    }
    return currencyFormatters[currency].format(amount);
  } catch {
    return `${currency} ${Math.round(amount).toLocaleString()}`;
  }
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
}

function renderPlan(plan) {
  const currency = escapeHtml(plan.currency);
  document.querySelector("#results-title").textContent = plan.destination;
  document.querySelector("#results-subtitle").textContent =
    `${formatDate(plan.start_date)} – ${formatDate(plan.end_date)} · ${plan.days} ${plan.days === 1 ? "day" : "days"} · ${plan.travelers} ${plan.travelers === 1 ? "traveler" : "travelers"}`;
  const location = plan.location_details || {};
  const coordinates = plan.coordinates || {};
  const locationMeta = [
    location.region,
    location.country,
    location.timezone,
    Number.isFinite(coordinates.lat) && Number.isFinite(coordinates.lon)
      ? `${coordinates.lat.toFixed(3)}, ${coordinates.lon.toFixed(3)}`
      : "",
  ].filter(Boolean);
  document.querySelector("#destination-meta").textContent = locationMeta.join(" · ");
  document.querySelector("#budget-total").textContent = money(plan.budget.total, currency);
  document.querySelector("#budget-note").textContent =
    `${plan.days}-day estimate · ${plan.travelers} ${plan.travelers === 1 ? "traveler" : "travelers"} · ${plan.budget.budget_tier} budget · ${currency} · ${plan.budget.accommodation_nights} hotel night(s)`;
  const transport = plan.transport;
  const modeName = { flight: "flight", train: "train", road: "road" }[transport.mode];
  const directDistance = `${transport.direct_distance_km.toLocaleString()} km direct`;
  const routeDistance = transport.mode === "flight" && transport.price_source === "amadeus"
    ? `${transport.origin_airport} → ${transport.destination_airport}`
    : transport.mode === "flight"
    ? directDistance
    : `${directDistance} · approx. ${transport.estimated_route_distance_km.toLocaleString()} km by ${modeName}`;
  document.querySelector("#transport-note").textContent =
    `${plan.origin} → ${plan.destination} · ${transport.round_trip ? "return trip" : "one-way"} by ${modeName} · ${routeDistance} · ${money(transport.total, currency)} total (${money(transport.per_traveler, currency)} per traveler)${transport.vehicles ? ` · ${transport.vehicles} ${transport.vehicles === 1 ? "vehicle" : "vehicles"}` : ""}`;
  document.querySelector("#budget-breakdown").innerHTML = Object.entries(plan.budget.categories)
    .map(([category, amount]) => `<div class="budget-row"><span>${escapeHtml(category.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase()))}</span><strong>${money(amount, currency)}</strong></div>`)
    .join("");
  const colors = ["#77947c", "#d3d987", "#e8a27e", "#92aaa0"];
  document.querySelector("#budget-bar").innerHTML = Object.values(plan.budget.categories)
    .map((amount, index) => `<i style="width:${plan.budget.total ? amount / plan.budget.total * 100 : 0}%;background:${colors[index]}"></i>`)
    .join("");
  renderTripMap(plan);
  renderWeather(plan.weather);
  renderItinerary(plan.itinerary);
  renderPlaces(plan.attractions);
  renderProviders(plan.providers);
}

function renderTripMap(plan) {
  const mapContainer = document.querySelector("#trip-map");
  const message = document.querySelector("#map-message");
  const routeLabel = document.querySelector("#map-route-label");
  const distance = document.querySelector("#map-distance");
  const origin = plan.origin_coordinates || {};
  const destination = plan.coordinates || {};
  const hasCoordinates = [origin.lat, origin.lon, destination.lat, destination.lon].every(Number.isFinite)
    && Math.abs(origin.lat) <= 90 && Math.abs(destination.lat) <= 90
    && Math.abs(origin.lon) <= 180 && Math.abs(destination.lon) <= 180;

  routeLabel.textContent = `${plan.origin} → ${plan.destination}`;
  distance.textContent = hasCoordinates
    ? `${plan.transport.direct_distance_km.toLocaleString()} km direct`
    : "Select places";
  if (!hasCoordinates || !window.L) {
    mapContainer.classList.add("hidden");
    message.textContent = !hasCoordinates
      ? "Select both places from the location suggestions to preview your route."
      : "The map could not load. Check your connection and try again.";
    message.classList.remove("hidden");
    return;
  }

  message.classList.add("hidden");
  mapContainer.classList.remove("hidden");
  if (!tripMap) {
    tripMap = window.L.map(mapContainer, { scrollWheelZoom: false });
    window.L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>',
    }).addTo(tripMap);
    tripMapRoute = window.L.layerGroup().addTo(tripMap);
  } else {
    tripMapRoute.clearLayers();
  }

  const from = [origin.lat, origin.lon];
  const to = [destination.lat, destination.lon];
  window.L.polyline([from, to], {
    color: "#2787f0",
    weight: 5,
    opacity: 0.9,
    dashArray: "8 8",
  }).addTo(tripMapRoute);
  window.L.circleMarker(from, {
    radius: 8,
    color: "#fff",
    weight: 3,
    fillColor: "#2585ff",
    fillOpacity: 1,
  }).bindPopup(escapeHtml(plan.origin)).addTo(tripMapRoute);
  window.L.circleMarker(to, {
    radius: 8,
    color: "#fff",
    weight: 3,
    fillColor: "#ef5b5b",
    fillOpacity: 1,
  }).bindPopup(escapeHtml(plan.destination)).addTo(tripMapRoute);

  const bounds = window.L.latLngBounds([from, to]);
  requestAnimationFrame(() => {
    tripMap.invalidateSize();
    tripMap.fitBounds(bounds, { padding: [28, 28], maxZoom: 9 });
  });
}

function renderLocationPreview() {
  const origin = selectedLocations.origin;
  const destination = selectedLocations.destination;
  const originName = origin?.name || document.querySelector("#origin").value.trim() || "Starting point";
  const destinationName = destination?.name || document.querySelector("#destination").value.trim() || "Destination";
  const directDistance = origin && destination
    ? Math.round(distanceBetween(origin, destination))
    : 0;
  renderTripMap({
    origin: originName,
    origin_coordinates: origin || {},
    destination: destinationName,
    coordinates: destination || {},
    transport: { direct_distance_km: directDistance },
  });
}

function distanceBetween(origin, destination) {
  const radians = (degrees) => degrees * Math.PI / 180;
  const latitudeDelta = radians(destination.lat - origin.lat);
  const longitudeDelta = radians(destination.lon - origin.lon);
  const startLatitude = radians(origin.lat);
  const endLatitude = radians(destination.lat);
  const value = Math.sin(latitudeDelta / 2) ** 2
    + Math.cos(startLatitude) * Math.cos(endLatitude) * Math.sin(longitudeDelta / 2) ** 2;
  return 6371 * 2 * Math.atan2(Math.sqrt(value), Math.sqrt(1 - value));
}

function formatDate(value) {
  return new Date(`${value}T12:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

function renderWeather(weather) {
  const container = document.querySelector("#weather-list");
  if (!weather.length) {
    container.innerHTML = '<p class="weather-empty">A forecast isn’t available for these dates yet. Check closer to departure.</p>';
    return;
  }
  container.innerHTML = weather.slice(0, 5).map((day) => `
    <div class="weather-day">
      <div class="weather-date">${new Date(`${day.date}T12:00:00`).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" })}</div>
      <div class="weather-symbol">${weatherIcon(day.condition)}</div>
      <div class="weather-temp">${day.high_c ?? "—"}° <span style="color:#9ba39d">/ ${day.low_c ?? "—"}°</span></div>
      <div class="weather-rain">${day.rain_chance == null ? "" : `${day.rain_chance}% rain`}</div>
    </div>`).join("");
}

function weatherIcon(condition) {
  if (/rain|drizzle|thunder/i.test(condition)) return "☂";
  if (/snow/i.test(condition)) return "❄";
  if (/cloud|overcast|fog/i.test(condition)) return "☁";
  return "☀";
}

function renderItinerary(itinerary) {
  document.querySelector("#itinerary-list").innerHTML = itinerary.map((day) => `
    <div class="day-plan">
      <div class="day-marker">DAY ${day.day}<span>${formatShortDate(day.date)}</span></div>
      <div>
        <div class="day-stops">
          <div><div class="stop-time">MORNING</div><div class="stop-name">${escapeHtml(day.morning.name)}</div>${day.morning.description ? `<div class="stop-description">${escapeHtml(day.morning.description)}</div>` : ""}</div>
          <div><div class="stop-time">AFTERNOON</div><div class="stop-name">${escapeHtml(day.afternoon.name)}</div>${day.afternoon.description ? `<div class="stop-description">${escapeHtml(day.afternoon.description)}</div>` : ""}</div>
        </div>
        <div class="day-note">${escapeHtml(day.note)}</div>
      </div>
    </div>`).join("");
}

function formatShortDate(value) {
  return new Date(`${value}T12:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function renderPlaces(places) {
  renderDestinationGallery(places);
  const container = document.querySelector("#places-list");
  if (!places.length) {
    container.innerHTML = '<p class="weather-empty">No verified nearby highlights were found. Try a nearby city or add an OpenTripMap API key for more point-of-interest results.</p>';
    return;
  }
  container.innerHTML = places.slice(0, 8).map((place, index) => `
    <div class="place-item">
      <span class="place-number">${String(index + 1).padStart(2, "0")}</span>
      <div class="place-main">
        <div class="place-name">${escapeHtml(place.name)}</div>
        <div class="place-category">${escapeHtml(place.category)}</div>
        ${place.description ? `<p class="place-description">${escapeHtml(place.description)}</p>` : ""}
        ${place.url ? `<a class="place-source" href="${escapeHtml(place.url)}" target="_blank" rel="noopener noreferrer">Read on Wikipedia ↗</a>` : ""}
      </div>
      ${place.distance == null ? "" : `<span class="place-distance">${(place.distance / 1000).toFixed(1)} km</span>`}
    </div>`).join("") + (places.some((place) => place.url)
      ? '<p class="source-attribution">Article summaries by Wikipedia contributors · CC BY-SA</p>'
      : "");
}

function renderDestinationGallery(places) {
  const section = document.querySelector("#destination-gallery-section");
  const gallery = document.querySelector("#destination-gallery");
  const photos = places.filter((place) =>
    typeof place.image_url === "string"
    && place.image_url.startsWith("https://")
    && typeof (place.image_page_url || place.url) === "string"
    && (place.image_page_url || place.url).startsWith("https://")
  ).slice(0, 3);

  gallery.innerHTML = photos.map((place) => `
    <figure class="destination-photo">
      <img src="${escapeHtml(place.image_url)}" alt="${escapeHtml(place.name)}" loading="lazy" />
      <figcaption>
        <span>${escapeHtml(place.name)}</span>
        <a href="${escapeHtml(place.image_page_url || place.url)}" target="_blank" rel="noopener noreferrer" aria-label="View photo credits and license for ${escapeHtml(place.name)}">Photo details ↗</a>
      </figcaption>
    </figure>`).join("");
  section.classList.toggle("hidden", photos.length === 0);

  gallery.querySelectorAll("img").forEach((image) => {
    image.addEventListener("error", () => {
      image.closest(".destination-photo").remove();
      if (!gallery.querySelector(".destination-photo")) {
        section.classList.add("hidden");
      }
    }, { once: true });
  });
}

function renderProviders(providers) {
  const names = { geoapify: "Geoapify", open_meteo_geocoding: "Location search", location_selection: "Selected location", opentripmap: "OpenTripMap", wikipedia: "Wikipedia nearby sights", open_meteo: "Open-Meteo weather", frankfurter: "Frankfurter", amadeus: "Amadeus flights" };
  document.querySelector("#provider-list").className = "provider-list";
  document.querySelector("#provider-list").innerHTML = Object.entries(providers)
    .map(([key, provider]) => `<span class="provider-pill ${escapeHtml(provider.status)}" title="${escapeHtml(provider.message)}">${names[key] || escapeHtml(key)}</span>`)
    .join("");
}

let toastTimer;
function showToast(message) {
  const toast = document.querySelector("#toast");
  toast.textContent = message;
  toast.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("show"), 2300);
}
