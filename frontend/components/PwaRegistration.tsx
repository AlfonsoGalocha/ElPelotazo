"use client";

import {useEffect} from "react";

export default function PwaRegistration() {
  useEffect(() => {
    if (!window.isSecureContext || !("serviceWorker" in navigator)) return;
    const register = () => {
      navigator.serviceWorker.register("/sw.js", {scope: "/", updateViaCache: "none"}).catch(() => {
        // Access policies can deny the worker while leaving the website available.
      });
    };
    if (document.readyState === "complete") {
      const idle = window.setTimeout(register, 0);
      return () => window.clearTimeout(idle);
    }
    window.addEventListener("load", register, {once: true});
    return () => window.removeEventListener("load", register);
  }, []);
  return null;
}
