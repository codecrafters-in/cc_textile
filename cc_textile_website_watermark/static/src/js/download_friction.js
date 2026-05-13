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

    const SAVE_KEYS = new Set(["s"]);

    function closestProtectedImage(target) {
        if (!(target instanceof Element)) {
            return null;
        }
        const image = target.closest(PROTECTED_IMAGE_SELECTOR);
        if (image) {
            return image;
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

    function observeProtectedImages() {
        const observer = new MutationObserver((mutations) => {
            for (const mutation of mutations) {
                for (const node of mutation.addedNodes) {
                    if (node instanceof Element) {
                        if (node.matches(PROTECTED_IMAGE_SELECTOR)) {
                            markProtectedImages(node.parentElement || document);
                        } else {
                            markProtectedImages(node);
                        }
                    }
                }
            }
        });
        observer.observe(document.documentElement, { childList: true, subtree: true });
    }

    function start() {
        markProtectedImages();
        observeProtectedImages();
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
