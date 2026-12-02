"use client";

import { useSyncExternalStore } from "react";

/*
 * The editor's name, set once in Settings and sent with every decision (Phase 6.5).
 * There are no logins until Phase 7, so it lives in this browser's localStorage.
 */
const KEY = "editoralflow.editorName";
const EVENT = "editoralflow:editor-name";

function read(): string {
  try {
    return localStorage.getItem(KEY) ?? "";
  } catch {
    return "";
  }
}

function subscribe(onChange: () => void) {
  window.addEventListener(EVENT, onChange);
  window.addEventListener("storage", onChange); // other tabs
  return () => {
    window.removeEventListener(EVENT, onChange);
    window.removeEventListener("storage", onChange);
  };
}

export function setEditorName(name: string) {
  try {
    localStorage.setItem(KEY, name.trim());
  } catch {
    // Private mode or blocked storage: the name simply is not remembered.
  }
  window.dispatchEvent(new Event(EVENT));
}

/** Current saved name; empty on the server and when none is set. */
export function useEditorName(): string {
  return useSyncExternalStore(subscribe, read, () => "");
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "?";
  return parts.slice(0, 2).map((part) => part[0]!.toUpperCase()).join("");
}
