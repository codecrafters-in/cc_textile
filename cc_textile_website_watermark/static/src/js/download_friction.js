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
                        } else {
                            markProtectedImages(node);
                            markProtectedLinks(node);
                        }
                    }
                }
            }
        });
        observer.observe(document.documentElement, { childList: true, subtree: true });
    }

    function start() {
        markProtectedImages();
        markProtectedLinks();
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
