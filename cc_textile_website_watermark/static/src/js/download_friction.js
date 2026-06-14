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

    function buildWatermarkBackground(text, opacity) {
        // Light, subtle watermark: soft gray text with a faint white halo so it
        // stays readable on light catalog photos without overpowering the image.
        const alpha = Math.max(0.08, Math.min(0.5, (opacity || 52) / 100 * 0.55));
        const haloAlpha = Math.min(0.5, alpha * 0.8);
        const tileW = 240;
        const tileH = 160;
        const safe = text
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;");
        const svg =
            `<svg xmlns='http://www.w3.org/2000/svg' width='${tileW}' height='${tileH}'>` +
            `<text x='${tileW / 2}' y='${tileH / 2}' fill='rgba(255,255,255,${alpha})' ` +
            `stroke='rgba(0,0,0,${(alpha * 0.4).toFixed(3)})' stroke-width='0.5' ` +
            `font-family='Arial, sans-serif' font-size='18' font-weight='bold' ` +
            `text-anchor='middle' transform='rotate(-38 ${tileW / 2} ${tileH / 2})'>${safe}</text>` +
            `</svg>`;
        return `url("data:image/svg+xml;utf8,${encodeURIComponent(svg)}")`;
    }

    function ensureOverlay(parent, text, opacity) {
        // Only force positioning when the parent isn't already a positioning
        // context, so we don't break elements like the viewer's absolute slide.
        if (window.getComputedStyle(parent).position === "static") {
            parent.classList.add("cc_textile_watermark_css_host");
        }
        let overlay = parent.querySelector(":scope > .cc_textile_watermark_css_overlay");
        if (!overlay) {
            overlay = document.createElement("span");
            overlay.className = "cc_textile_watermark_css_overlay";
            overlay.setAttribute("aria-hidden", "true");
            parent.appendChild(overlay);
        }
        overlay.style.backgroundImage = buildWatermarkBackground(text, opacity);
    }

    function applyCssWatermarks(root = document) {
        root.querySelectorAll("img.cc_textile_watermark_css[data-cc-wm-text]").forEach((image) => {
            if (image.dataset.ccWmApplied) {
                return;
            }
            const text = image.getAttribute("data-cc-wm-text");
            const parent = image.parentElement;
            if (!text || !parent) {
                return;
            }
            image.dataset.ccWmApplied = "1";
            const opacity = parseInt(image.getAttribute("data-cc-wm-opacity"), 10) || 52;
            ensureOverlay(parent, text, opacity);
        });
    }

    // Elements whose product image is a CSS background (e.g. the Design-of-the-Day
    // card media). The element itself is the image box, so overlay it directly.
    function applyBackgroundWatermarks(root = document) {
        root.querySelectorAll(".cc_textile_watermark_css_bg[data-cc-wm-text]").forEach((element) => {
            if (element.dataset.ccWmApplied) {
                return;
            }
            const text = element.getAttribute("data-cc-wm-text");
            if (!text) {
                return;
            }
            element.dataset.ccWmApplied = "1";
            const opacity = parseInt(element.getAttribute("data-cc-wm-opacity"), 10) || 52;
            ensureOverlay(element, text, opacity);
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
        if (!source) {
            return null;
        }
        return {
            text: source.getAttribute("data-cc-wm-text"),
            opacity: parseInt(source.getAttribute("data-cc-wm-opacity"), 10) || 52,
        };
    }

    function syncOverlayToImage(overlay, image) {
        const parent = overlay.parentElement;
        if (!parent) {
            return;
        }
        const imgRect = image.getBoundingClientRect();
        if (!imgRect.width || !imgRect.height) {
            return;
        }
        const parentRect = parent.getBoundingClientRect();
        overlay.style.inset = "auto";
        overlay.style.left = `${imgRect.left - parentRect.left}px`;
        overlay.style.top = `${imgRect.top - parentRect.top}px`;
        overlay.style.width = `${imgRect.width}px`;
        overlay.style.height = `${imgRect.height}px`;
    }

    // For the viewer the image is centered inside a full-screen container, so the
    // overlay must track the image's rendered box rather than fill the container.
    function ensureFittedOverlay(image, text, opacity) {
        const parent = image.parentElement;
        if (!parent) {
            return;
        }
        if (window.getComputedStyle(parent).position === "static") {
            parent.classList.add("cc_textile_watermark_css_host");
        }
        let overlay = parent.querySelector(":scope > .cc_textile_watermark_css_overlay");
        if (!overlay) {
            overlay = document.createElement("span");
            overlay.className = "cc_textile_watermark_css_overlay";
            overlay.setAttribute("aria-hidden", "true");
            parent.appendChild(overlay);
        }
        overlay.style.inset = "auto";
        overlay.style.backgroundImage = buildWatermarkBackground(text, opacity);
        const sync = () => syncOverlayToImage(overlay, image);
        if (window.ResizeObserver) {
            if (image.__ccWmResizeObserver) {
                image.__ccWmResizeObserver.disconnect();
            }
            const observer = new ResizeObserver(sync);
            observer.observe(image);
            image.__ccWmResizeObserver = observer;
        } else {
            sync();
            image.addEventListener("load", sync, { once: true });
        }
        window.addEventListener("resize", sync);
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
        images.forEach((image) => {
            if (image.dataset.ccWmApplied || !image.parentElement) {
                return;
            }
            image.dataset.ccWmApplied = "1";
            image.classList.add("cc_textile_watermark_protected");
            image.setAttribute("draggable", "false");
            ensureFittedOverlay(image, label.text, label.opacity);
        });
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
