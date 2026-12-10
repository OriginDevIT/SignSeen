/* SignSeen embedded signing (#262) - host-page loader.
 *
 * Usage:
 *   <div id="signseen-embed"></div>
 *   <script src="https://getsignseen.com/embed.js"></script>
 *   <script>
 *     SignSeenEmbed.create({
 *       container: document.getElementById("signseen-embed"),
 *       src: "https://getsignseen.com/embed/s/<signer-token>?parent=https://app.example.com",
 *       origin: "https://getsignseen.com",
 *       onSigned: function (event) { console.log("signed", event); },
 *       onError: function (event) { console.error("embed error", event); },
 *     });
 *   </script>
 *
 * The iframe is the ceremony: the host page never sees the signing
 * token, another signer's link, or account data. Events carry only
 * the ceremony's public outcome. The host must pass the SignSeen
 * origin it embeds and verify it (this script drops messages from
 * any other origin). See docs/embedded-signing.md for the raw
 * iframe snippet, sizing, events, and failure handling.
 *
 * No dependencies. Serve it from the SignSeen host itself so the
 * loader and the iframe share one origin to trust.
 */
(function () {
  "use strict";

  var EVENT_TYPES = [
    "signseen:ready",
    "signseen:step",
    "signseen:signed",
    "signseen:error",
    "signseen:resize",
  ];

  function isEmbedEvent(data) {
    if (!data || typeof data !== "object" || typeof data.type !== "string") {
      return false;
    }
    if (EVENT_TYPES.indexOf(data.type) === -1) return false;
    if (data.type === "signseen:step" && typeof data.step !== "string") {
      return false;
    }
    if (
      data.type === "signseen:signed" &&
      (typeof data.document_final !== "boolean" ||
        typeof data.audit_seal !== "string" ||
        typeof data.chain_valid !== "boolean")
    ) {
      return false;
    }
    if (data.type === "signseen:error" && typeof data.message !== "string") {
      return false;
    }
    if (data.type === "signseen:resize" && typeof data.height !== "number") {
      return false;
    }
    return true;
  }

  function create(options) {
    if (!options || !options.container) {
      throw new Error("SignSeenEmbed.create: container is required");
    }
    if (!options.src) {
      throw new Error("SignSeenEmbed.create: src is required");
    }
    if (!options.origin) {
      throw new Error("SignSeenEmbed.create: origin is required");
    }

    var iframe = document.createElement("iframe");
    iframe.src = options.src;
    iframe.title = options.title || "Sign document";
    // The witness-photo step uses the front camera; without
    // allow="camera" the camera cannot start inside the frame.
    iframe.setAttribute("allow", "camera");
    iframe.style.width = "100%";
    iframe.style.border = "0";
    iframe.style.display = "block";
    iframe.style.height = (options.height || 720) + "px";
    iframe.style.minHeight = "480px";
    options.container.appendChild(iframe);

    function onMessage(event) {
      if (event.origin !== options.origin) return;
      if (!isEmbedEvent(event.data)) return;
      var data = event.data;
      if (data.type === "signseen:resize" && options.autoResize !== false) {
        iframe.style.height = Math.max(data.height, 480) + "px";
      }
      if (data.type === "signseen:ready" && options.onReady) {
        options.onReady(data);
      }
      if (data.type === "signseen:step" && options.onStep) {
        options.onStep(data);
      }
      if (data.type === "signseen:signed" && options.onSigned) {
        options.onSigned(data);
      }
      if (data.type === "signseen:error" && options.onError) {
        options.onError(data);
      }
      if (options.onEvent) options.onEvent(data);
    }

    window.addEventListener("message", onMessage);

    return {
      iframe: iframe,
      destroy: function () {
        window.removeEventListener("message", onMessage);
        if (iframe.parentNode) iframe.parentNode.removeChild(iframe);
      },
    };
  }

  window.SignSeenEmbed = { create: create };
})();
