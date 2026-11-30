/*
 * Live preview for product photo rows in the admin.
 *
 * The preview box is a square that crops the photo exactly like the shop does, so a
 * photo can be judged before saving: choosing a file shows it at once, pasting a URL
 * shows that picture, and clearing both goes back to the saved photo (or the empty
 * placeholder). Works for rows added with "Add another Product image" too, because the
 * listeners sit on the document.
 */
(function () {
    "use strict";

    function previewFor(input) {
        var row = input.closest("tr, .inline-related");
        return row ? row.querySelector(".product-photo-preview") : null;
    }

    function show(box, src) {
        var img = box.querySelector("img");
        if (!img) return;
        if (src) {
            img.src = src;
            box.classList.remove("is-empty");
        } else {
            img.removeAttribute("src");
            box.classList.add("is-empty");
        }
    }

    function isHttpUrl(value) {
        return /^https?:\/\/\S+$/i.test(value);
    }

    function restore(box, row) {
        var urlInput = row.querySelector('input[name$="-image_url"]');
        var typed = urlInput ? urlInput.value.trim() : "";
        show(box, isHttpUrl(typed) ? typed : box.getAttribute("data-original") || "");
    }

    document.addEventListener("change", function (event) {
        var input = event.target;
        if (!input.matches || !input.matches('input[type="file"].image-upload-field')) return;
        var box = previewFor(input);
        if (!box) return;
        if (box.dataset.objectUrl) {
            URL.revokeObjectURL(box.dataset.objectUrl);
            delete box.dataset.objectUrl;
        }
        var file = input.files && input.files[0];
        if (file) {
            box.dataset.objectUrl = URL.createObjectURL(file);
            show(box, box.dataset.objectUrl);
        } else {
            restore(box, input.closest("tr, .inline-related"));
        }
    });

    document.addEventListener("input", function (event) {
        var input = event.target;
        if (!input.matches || !input.matches('input[name$="-image_url"]')) return;
        var box = previewFor(input);
        if (!box || box.dataset.objectUrl) return; // a chosen file wins over the URL box
        var value = input.value.trim();
        if (isHttpUrl(value)) {
            show(box, value);
        } else if (!value) {
            show(box, box.getAttribute("data-original") || "");
        }
    });
})();
