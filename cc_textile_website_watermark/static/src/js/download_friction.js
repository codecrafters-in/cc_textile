(function () {
    "use strict";

    if (window.__ccTextileWatermarkDownloadFriction) {
        return;
    }
    window.__ccTextileWatermarkDownloadFriction = true;

    const PROTECTED_IMAGE_SELECTOR = [
        "img.cc_textile_watermark_protected",
        'img[src*="/cc_textile/watermark/"]',
        'img[src*="/cc_textile/set_builder/watermark/"]',
        'img[data-zoom-image*="/cc_textile/watermark/"]',
        'img[data-zoom-image*="/cc_textile/set_builder/watermark/"]',
    ].join(",");
    const PROTECTED_LINK_SELECTOR = [
        "a.cc_textile_watermark_viewer_link",
        'a[href*="/cc_textile/watermark/"]',
        'a[href*="/cc_textile/set_builder/watermark/"]',
    ].join(",");

    const SAVE_KEYS = new Set(["s"]);

    function closestProtectedImage(target) {
        if (!(target instanceof Element)) {
            return null;
        }
        const image = target.closest(PROTECTED_IMAGE_SELECTOR);
        if (image) {
            return image;
        }
        const link = target.closest(PROTECTED_LINK_SELECTOR);
        if (link) {
            return link;
        }
        const viewer = target.closest(
            ".o_wsale_image_viewer,.o_wsale_image_viewer_image,.o_wsale_image_viewer_void"
        );
        if (viewer && viewer.querySelector(PROTECTED_IMAGE_SELECTOR)) {
            return viewer;
        }
        return null;
    }

    function markProtectedImages(root = document) {
        root.querySelectorAll(PROTECTED_IMAGE_SELECTOR).forEach((image) => {
            image.classList.add("cc_textile_watermark_protected");
            image.setAttribute("draggable", "false");
            image.setAttribute("data-cc-textile-download-friction", "1");
        });
    }

    // --- CSS watermark ------------------------------------------------------
    // The label is painted as a repeating SVG tile. Both the tile and the font
    // size are derived from the box the watermark is painted on, so the label is
    // never cut in half by the tile edge and never spills outside the picture.

    const WM_ANGLE_DEG = 38;
    const WM_ANGLE = (WM_ANGLE_DEG * Math.PI) / 180;
    const WM_COS = Math.cos(WM_ANGLE);
    const WM_SIN = Math.sin(WM_ANGLE);
    const WM_LINE = 1.25; // line box height, in font sizes
    const WM_MIN_FONT = 8;
    const WM_COMFORT_FONT = 12; // below this, try wrapping instead of shrinking
    const WM_MAX_FONT = 20;

    const wmTextWidths = new Map();
    const wmTiles = new Map();
    let wmMeasureContext;

    // Width of `text` drawn at font-size 100, so any other size is a scale of it.
    function textWidthAt100(text) {
        if (wmTextWidths.has(text)) {
            return wmTextWidths.get(text);
        }
        if (wmMeasureContext === undefined) {
            try {
                wmMeasureContext = document.createElement("canvas").getContext("2d");
            } catch (error) {
                wmMeasureContext = null;
            }
        }
        let width;
        if (wmMeasureContext) {
            wmMeasureContext.font = "bold 100px Arial, Helvetica, sans-serif";
            width = wmMeasureContext.measureText(text).width;
        } else {
            width = text.length * 55;
        }
        width = Math.max(width, 1);
        wmTextWidths.set(text, width);
        return width;
    }

    // A tile that is exactly the rotated bounding box of the label plus a gap, so
    // a tile always holds one whole label instead of clipping it.
    function watermarkTile(lines, opacity, fontSize) {
        const key = `${fontSize}|${opacity}|${lines.join("\n")}`;
        const cached = wmTiles.get(key);
        if (cached) {
            return cached;
        }
        // Light, subtle watermark: soft white text with a faint dark halo so it
        // stays readable on light catalog photos without overpowering the image.
        const alpha = Math.max(0.08, Math.min(0.5, ((opacity || 52) / 100) * 0.55));
        const textW = (Math.max(...lines.map(textWidthAt100)) * fontSize) / 100;
        const textH = fontSize * WM_LINE * lines.length;
        const contentW = textW * WM_COS + textH * WM_SIN;
        const contentH = textW * WM_SIN + textH * WM_COS;
        const gap = fontSize * 2.2;
        const tileW = Math.ceil(contentW + gap);
        const tileH = Math.ceil(contentH + gap);
        const centerX = tileW / 2;
        const firstDy = 0.35 - ((lines.length - 1) * WM_LINE) / 2;
        const spans = lines
            .map((line, index) => {
                const safe = line
                    .replace(/&/g, "&amp;")
                    .replace(/</g, "&lt;")
                    .replace(/>/g, "&gt;");
                const dy = index ? WM_LINE : firstDy;
                return `<tspan x='${centerX}' dy='${dy.toFixed(3)}em'>${safe}</tspan>`;
            })
            .join("");
        const svg =
            `<svg xmlns='http://www.w3.org/2000/svg' width='${tileW}' height='${tileH}' ` +
            `viewBox='0 0 ${tileW} ${tileH}'>` +
            `<text x='${centerX}' y='${tileH / 2}' fill='rgba(255,255,255,${alpha})' ` +
            `stroke='rgba(0,0,0,${(alpha * 0.4).toFixed(3)})' stroke-width='0.5' ` +
            `font-family='Arial, Helvetica, sans-serif' font-size='${fontSize}' font-weight='bold' ` +
            `text-anchor='middle' transform='rotate(-${WM_ANGLE_DEG} ${centerX} ${tileH / 2})'>${spans}</text>` +
            `</svg>`;
        const tile = {
            key,
            image: `url("data:image/svg+xml;utf8,${encodeURIComponent(svg)}")`,
            contentW,
            contentH,
        };
        wmTiles.set(key, tile);
        return tile;
    }

    // Biggest font size at which the rotated label still fits inside the box.
    function fontSizeFor(lines, width, height) {
        const unit = Math.max(...lines.map(textWidthAt100)) / 100;
        const block = lines.length * WM_LINE;
        const byWidth = width / (unit * WM_COS + block * WM_SIN);
        const byHeight = height / (unit * WM_SIN + block * WM_COS);
        return Math.min(WM_MAX_FONT, Math.min(byWidth, byHeight) * 0.92);
    }

    // Break the label at the space nearest its middle, so a long label can use a
    // readable size on a narrow box instead of shrinking to nothing.
    function wrapLabel(text) {
        const middle = text.length / 2;
        let split = -1;
        for (let index = 0; index < text.length; index++) {
            if (text[index] === " " && (split < 0 || Math.abs(index - middle) < Math.abs(split - middle))) {
                split = index;
            }
        }
        return split > 0 ? [text.slice(0, split), text.slice(split + 1)] : null;
    }

    // Pick what to paint: the whole label if it fits, wrapped over two lines when
    // that reads better, and the short label (customer id only) when the box is
    // too small for anything else - a tiny thumbnail gets "#42" rather than a
    // meaningless fragment of the product name.
    function watermarkStyleFor(label, boxW, boxH) {
        const width = Math.max(24, boxW);
        const height = Math.max(24, boxH);
        let lines = [label.text];
        let fontSize = fontSizeFor(lines, width, height);
        if (fontSize < WM_COMFORT_FONT) {
            const wrapped = wrapLabel(label.text);
            if (wrapped) {
                const wrappedSize = fontSizeFor(wrapped, width, height);
                if (wrappedSize > fontSize) {
                    lines = wrapped;
                    fontSize = wrappedSize;
                }
            }
        }
        if (fontSize < WM_MIN_FONT && label.short && label.short !== label.text) {
            lines = [label.short];
            fontSize = fontSizeFor(lines, width, height);
        }
        fontSize = Math.max(WM_MIN_FONT, Math.floor(fontSize));
        const tile = watermarkTile(lines, label.opacity, fontSize);
        // Lay the pattern out as a whole number of repeats and express it in
        // *percentages* of the image box. Two consequences, both wanted: the
        // pattern always ends on a tile edge (no label is ever cut), and it
        // rescales with the picture instead of reflowing, so zooming feels like
        // zooming a watermark that was baked into the photo.
        const columns = Math.max(1, Math.floor(width / tile.contentW));
        const rows = Math.max(1, Math.floor(height / tile.contentH));
        return {
            key: `${tile.key}|${columns}x${rows}`,
            image: tile.image,
            size: `${(100 / columns).toFixed(4)}% ${(100 / rows).toFixed(4)}%`,
        };
    }

    function cssNumber(value) {
        const parsed = parseFloat(value);
        return Number.isFinite(parsed) ? parsed : 0;
    }

    // Where the picture actually is inside the <img> box: with object-fit:
    // contain the box is usually taller or wider than the photo, and painting
    // the watermark on the whole box makes it spill onto the empty area beside
    // the image.
    function contentBoxIn(boxW, boxH, image, style) {
        const naturalW = image.naturalWidth;
        const naturalH = image.naturalHeight;
        const fit = style.objectFit || "fill";
        if (!naturalW || !naturalH || (fit !== "contain" && fit !== "scale-down")) {
            return { x: 0, y: 0, width: boxW, height: boxH };
        }
        let scale = Math.min(boxW / naturalW, boxH / naturalH);
        if (fit === "scale-down") {
            scale = Math.min(scale, 1);
        }
        const width = naturalW * scale;
        const height = naturalH * scale;
        const position = (style.objectPosition || "50% 50%").split(" ");
        const posX = position[0] || "50%";
        const posY = position[1] || "50%";
        return {
            x: posX.includes("%") ? ((boxW - width) * cssNumber(posX)) / 100 : cssNumber(posX),
            y: posY.includes("%") ? ((boxH - height) * cssNumber(posY)) / 100 : cssNumber(posY),
            width,
            height,
        };
    }

    // The pattern is decided once per image and then only ever scaled, so a zoom
    // never changes how many labels there are or how dense they look.
    function paintOverlay(overlay, owner, label, boxW, boxH) {
        let pattern = owner.__ccWmPattern;
        // Only redo the layout if the box changed size by a lot - a first
        // measurement taken before the real one (lazy loading, a late
        // stylesheet) shouldn't lock in a silly density. A zoom leaves the
        // layout box untouched, so it never lands here.
        if (pattern && (boxW / pattern.boxW > 3 || pattern.boxW / boxW > 3)) {
            pattern = null;
        }
        if (!pattern) {
            pattern = watermarkStyleFor(label, boxW, boxH);
            pattern.boxW = boxW;
            owner.__ccWmPattern = pattern;
        }
        if (overlay.dataset.ccWmTile === pattern.key) {
            return;
        }
        overlay.dataset.ccWmTile = pattern.key;
        overlay.style.backgroundImage = pattern.image;
        overlay.style.backgroundSize = pattern.size;
    }

    function createOverlay(host, fill) {
        // Only force positioning when the host isn't already a positioning
        // context, so we don't break elements like the viewer's absolute slide.
        if (window.getComputedStyle(host).position === "static") {
            host.classList.add("cc_textile_watermark_css_host");
        }
        // Drop leftovers: an overlay whose owner image is gone (or that came in
        // with a cloned node) would keep the geometry of a box that no longer
        // exists. JS properties don't survive cloneNode, so an ownerless overlay
        // is by definition stale.
        host.querySelectorAll(":scope > .cc_textile_watermark_css_overlay").forEach((node) => {
            if (!node.__ccWmOwner || !node.__ccWmOwner.isConnected) {
                node.remove();
            }
        });
        const overlay = document.createElement("span");
        overlay.className = "cc_textile_watermark_css_overlay";
        if (fill) {
            overlay.classList.add("cc_textile_watermark_css_overlay_fill");
        }
        overlay.setAttribute("aria-hidden", "true");
        host.appendChild(overlay);
        return overlay;
    }

    // One overlay per image (never shared between carousel slides), always
    // re-measured from the live layout so browser zoom can't leave it stale.
    const trackedImages = new Set();
    const trackedBoxes = new Set();
    let syncScheduled = false;

    function syncImage(image) {
        let overlay = image.__ccWmOverlay;
        const label = image.__ccWmLabel;
        if (!overlay || !label) {
            return;
        }
        if (!overlay.isConnected || overlay.parentElement !== image.parentElement) {
            // The image was moved (or removed) by another script: follow it,
            // never leave the overlay painting over its old spot.
            overlay.remove();
            if (!image.isConnected || !image.parentElement) {
                untrackImage(image);
                return;
            }
            overlay = createOverlay(image.parentElement, false);
            overlay.__ccWmOwner = image;
            image.__ccWmOverlay = overlay;
        }
        const host = overlay.parentElement;
        const style = window.getComputedStyle(image);
        let left;
        let top;
        let inner;
        // An image viewer zooms with transform: scale3d(), which fires no resize
        // event of any kind - chasing getBoundingClientRect() is exactly how the
        // watermark ends up frozen at the wrong size, sprayed across the page.
        // When the image carries a transform, measure its *layout* box instead
        // (offsetLeft/Width ignore transforms) and hand the transform itself to
        // the overlay. Untransformed images keep the rect path: it is sub-pixel
        // accurate, where offset* is rounded to whole pixels.
        const declared = image.style.transform;
        const computed = style.transform && style.transform !== "none" ? style.transform : "";
        const transform = declared || computed;
        const layout = image.offsetParent === host && Boolean(transform);
        if (layout) {
            inner = contentBoxIn(image.offsetWidth, image.offsetHeight, image, style);
            left = image.offsetLeft + inner.x;
            top = image.offsetTop + inner.y;
        } else {
            const rect = image.getBoundingClientRect();
            const hostRect = host.getBoundingClientRect();
            const hostStyle = window.getComputedStyle(host);
            inner = contentBoxIn(rect.width, rect.height, image, style);
            // Absolute offsets resolve against the padding box, rects are border boxes.
            left = rect.left - hostRect.left - cssNumber(hostStyle.borderLeftWidth) + inner.x;
            top = rect.top - hostRect.top - cssNumber(hostStyle.borderTopWidth) + inner.y;
        }
        if (inner.width < 8 || inner.height < 8) {
            // Hide rather than keep the previous geometry: a stale box is exactly
            // how the watermark ends up painted outside the image.
            overlay.style.display = "none";
            return;
        }
        overlay.style.display = "";
        overlay.style.inset = "auto";
        overlay.style.left = `${left}px`;
        overlay.style.top = `${top}px`;
        overlay.style.width = `${inner.width}px`;
        overlay.style.height = `${inner.height}px`;
        if (layout) {
            // Same transform, same origin point, same easing: the browser moves
            // and scales the watermark together with the picture, so a zoom can
            // never drift it out of the image or change its density. Note the
            // *declared* transform is preferred over the computed one: while a
            // transition runs, the computed value is the half-way frame, and
            // copying that would leave the overlay chasing the image.
            const origin = (style.transformOrigin || "0px 0px").split(" ");
            const duration = (style.transitionDuration || "0s").split(",")[0].trim();
            const easing = (style.transitionTimingFunction || "ease").split(",")[0].trim();
            overlay.style.transform = transform;
            overlay.style.transformOrigin =
                `${cssNumber(origin[0]) - inner.x}px ${cssNumber(origin[1]) - inner.y}px`;
            // Only the transform: the overlay's own box must never lag behind.
            overlay.style.transition = parseFloat(duration) > 0 ? `transform ${duration} ${easing}` : "";
        } else if (overlay.style.transform) {
            overlay.style.transform = "";
            overlay.style.transformOrigin = "";
            overlay.style.transition = "";
        }
        paintOverlay(overlay, image, label, inner.width, inner.height);
    }

    function syncBox(element) {
        const overlay = element.__ccWmOverlay;
        const label = element.__ccWmLabel;
        if (!overlay || !label) {
            return;
        }
        const rect = element.getBoundingClientRect();
        if (!rect.width || !rect.height) {
            return;
        }
        paintOverlay(overlay, element, label, rect.width, rect.height);
    }

    function untrackImage(image) {
        trackedImages.delete(image);
        if (image.__ccWmObserver) {
            image.__ccWmObserver.disconnect();
        }
        if (image.__ccWmStyleObserver) {
            image.__ccWmStyleObserver.disconnect();
        }
        delete image.__ccWmObserver;
        delete image.__ccWmStyleObserver;
        delete image.__ccWmOverlay;
        delete image.__ccWmLabel;
        delete image.__ccWmPattern;
        delete image.dataset.ccWmApplied;
    }

    function syncAll() {
        syncScheduled = false;
        trackedImages.forEach((image) => {
            if (!image.isConnected) {
                untrackImage(image);
            } else {
                syncImage(image);
            }
        });
        trackedBoxes.forEach((element) => {
            if (!element.isConnected) {
                trackedBoxes.delete(element);
            } else {
                syncBox(element);
            }
        });
    }

    function scheduleSync() {
        if (syncScheduled) {
            return;
        }
        syncScheduled = true;
        window.requestAnimationFrame(syncAll);
    }

    function labelFrom(element) {
        const text = element.getAttribute("data-cc-wm-text");
        if (!text) {
            return null;
        }
        return {
            text,
            short: element.getAttribute("data-cc-wm-short") || "",
            opacity: parseInt(element.getAttribute("data-cc-wm-opacity"), 10) || 52,
        };
    }

    function trackImage(image, label) {
        if (image.__ccWmLabel || !image.parentElement || !label || !label.text) {
            return;
        }
        image.dataset.ccWmApplied = "1";
        image.classList.add("cc_textile_watermark_protected");
        image.setAttribute("draggable", "false");
        image.__ccWmLabel = label;
        image.__ccWmOverlay = createOverlay(image.parentElement, false);
        image.__ccWmOverlay.__ccWmOwner = image;
        trackedImages.add(image);
        image.addEventListener("load", () => syncImage(image));
        if (window.ResizeObserver) {
            const observer = new ResizeObserver(() => syncImage(image));
            observer.observe(image);
            observer.observe(image.parentElement);
            image.__ccWmObserver = observer;
        }
        // A zoom is an inline style change on the image and nothing else: no
        // resize, no scroll, no layout event. Watch the attribute itself, and
        // re-check once any transition it started has settled.
        const styleObserver = new MutationObserver(() => syncImage(image));
        styleObserver.observe(image, { attributes: true, attributeFilter: ["style", "class", "src"] });
        image.__ccWmStyleObserver = styleObserver;
        image.addEventListener("transitionend", () => syncImage(image));
        syncImage(image);
    }

    function applyCssWatermarks(root = document) {
        root.querySelectorAll("img.cc_textile_watermark_css[data-cc-wm-text]").forEach((image) => {
            trackImage(image, labelFrom(image));
        });
    }

    // Elements whose product image is a CSS background (e.g. the Design-of-the-Day
    // card media). The element itself is the image box, so overlay it directly.
    function applyBackgroundWatermarks(root = document) {
        root.querySelectorAll(".cc_textile_watermark_css_bg[data-cc-wm-text]").forEach((element) => {
            if (element.__ccWmLabel) {
                return;
            }
            const label = labelFrom(element);
            if (!label) {
                return;
            }
            element.dataset.ccWmApplied = "1";
            element.__ccWmLabel = label;
            element.__ccWmOverlay = createOverlay(element, true);
            element.__ccWmOverlay.__ccWmOwner = element;
            trackedBoxes.add(element);
            if (window.ResizeObserver) {
                const observer = new ResizeObserver(() => syncBox(element));
                observer.observe(element);
                element.__ccWmObserver = observer;
            }
            syncBox(element);
        });
    }

    // The website_sale fullscreen viewer renders its own <img> with a clean
    // /web/image src, so it carries no watermark data. Reuse the label already
    // present on the page (same product + partner) to overlay those images too.
    const VIEWER_IMAGE_SELECTOR = [
        ".o_wsale_image_viewer_void > img",
        ".o_wsale_image_viewer img",
        "img.cc_textile_watermark_viewer_image",
    ].join(",");

    function pageWatermarkLabel() {
        const source = document.querySelector("[data-cc-wm-text]");
        return source ? labelFrom(source) : null;
    }

    function applyViewerWatermarks(root = document) {
        const images = new Set(root.querySelectorAll(VIEWER_IMAGE_SELECTOR));
        if (root instanceof Element && root.matches(VIEWER_IMAGE_SELECTOR)) {
            images.add(root);
        }
        if (!images.size) {
            return;
        }
        const label = pageWatermarkLabel();
        if (!label || !label.text) {
            return;
        }
        images.forEach((image) => trackImage(image, label));
    }

    function closeViewer(viewer) {
        viewer.remove();
        document.body.classList.remove("cc_textile_watermark_viewer_open");
    }

    function openViewer(src, alt = "") {
        const existingViewer = document.querySelector(".cc_textile_watermark_viewer");
        if (existingViewer) {
            closeViewer(existingViewer);
        }

        const viewer = document.createElement("div");
        viewer.className = "cc_textile_watermark_viewer";
        viewer.setAttribute("role", "dialog");
        viewer.setAttribute("aria-modal", "true");
        viewer.tabIndex = -1;

        const closeButton = document.createElement("button");
        closeButton.type = "button";
        closeButton.className = "cc_textile_watermark_viewer_close";
        closeButton.setAttribute("aria-label", "Close");
        closeButton.textContent = "\u00d7";

        const image = document.createElement("img");
        image.className = "cc_textile_watermark_protected cc_textile_watermark_viewer_image";
        image.src = src;
        image.alt = alt;
        image.draggable = false;
        image.setAttribute("data-cc-textile-download-friction", "1");

        viewer.append(closeButton, image);
        document.body.append(viewer);
        document.body.classList.add("cc_textile_watermark_viewer_open");
        viewer.focus({ preventScroll: true });

        closeButton.addEventListener("click", () => closeViewer(viewer));
        viewer.addEventListener("click", (ev) => {
            if (ev.target === viewer) {
                closeViewer(viewer);
            }
        });
        const closeOnEscape = (ev) => {
            if (ev.key === "Escape" && viewer.isConnected) {
                closeViewer(viewer);
                document.removeEventListener("keydown", closeOnEscape, true);
            }
        };
        document.addEventListener("keydown", closeOnEscape, true);
    }

    function markProtectedLinks(root = document) {
        root.querySelectorAll(PROTECTED_LINK_SELECTOR).forEach((link) => {
            link.classList.add("cc_textile_watermark_viewer_link");
            link.removeAttribute("target");
            link.setAttribute("data-cc-textile-download-friction", "1");
        });
    }

    function preventProtectedImageDefault(ev) {
        if (closestProtectedImage(ev.target)) {
            ev.preventDefault();
        }
    }

    function preventPageSaveWhenProtectedImagesExist(ev) {
        if (
            (ev.ctrlKey || ev.metaKey)
            && SAVE_KEYS.has(String(ev.key).toLowerCase())
            && document.querySelector(PROTECTED_IMAGE_SELECTOR)
        ) {
            ev.preventDefault();
        }
    }

    function openProtectedImageLink(ev) {
        const link = ev.target instanceof Element ? ev.target.closest(PROTECTED_LINK_SELECTOR) : null;
        if (!link) {
            return;
        }
        ev.preventDefault();
        ev.stopPropagation();

        const image = link.querySelector("img");
        openViewer(link.href, image?.alt || link.getAttribute("aria-label") || "");
    }

    function observeProtectedImages() {
        const observer = new MutationObserver((mutations) => {
            for (const mutation of mutations) {
                for (const node of mutation.addedNodes) {
                    if (node instanceof Element) {
                        if (node.matches(PROTECTED_IMAGE_SELECTOR)) {
                            markProtectedImages(node.parentElement || document);
                            markProtectedLinks(node.parentElement || document);
                            applyCssWatermarks(node.parentElement || document);
                        } else {
                            markProtectedImages(node);
                            markProtectedLinks(node);
                            applyCssWatermarks(node);
                        }
                        applyBackgroundWatermarks(node);
                        applyViewerWatermarks(node);
                    }
                }
            }
        });
        observer.observe(document.documentElement, { childList: true, subtree: true });
    }

    function start() {
        markProtectedImages();
        markProtectedLinks();
        applyCssWatermarks();
        applyBackgroundWatermarks();
        applyViewerWatermarks();
        observeProtectedImages();
        // Browser zoom, a rotated phone or a sliding carousel all move the image
        // under its overlay: re-measure instead of trusting the last layout.
        window.addEventListener("resize", scheduleSync);
        window.addEventListener("orientationchange", scheduleSync);
        window.addEventListener("load", scheduleSync);
        document.addEventListener("slid.bs.carousel", scheduleSync, true);
        if (window.visualViewport) {
            window.visualViewport.addEventListener("resize", scheduleSync);
        }
        document.addEventListener("click", openProtectedImageLink, true);
        document.addEventListener("auxclick", openProtectedImageLink, true);
        document.addEventListener("contextmenu", preventProtectedImageDefault, true);
        document.addEventListener("dragstart", preventProtectedImageDefault, true);
        document.addEventListener("selectstart", preventProtectedImageDefault, true);
        document.addEventListener("keydown", preventPageSaveWhenProtectedImagesExist, true);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", start, { once: true });
    } else {
        start();
    }
})();
