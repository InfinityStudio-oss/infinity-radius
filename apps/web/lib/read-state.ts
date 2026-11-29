"use client";

import { useCallback, useSyncExternalStore } from "react";

/**
 * Per-browser "seen" markers for notifications and What's New. Stores only
 * opaque event IDs — nothing sensitive — and survives refreshes. Storage
 * failures degrade to "everything unread", never an error.
 */
const listeners = new Set<() => void>();
const memory = new Map<string, string>();

function read(key: string): string[] {
  try {
    const raw = localStorage.getItem(key) ?? memory.get(key) ?? "[]";
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter((v): v is string => typeof v === "string") : [];
  } catch {
    return [];
  }
}

function write(key: string, ids: string[]): void {
  const value = JSON.stringify(ids.slice(-300));
  memory.set(key, value);
  try {
    localStorage.setItem(key, value);
  } catch {
    // in-memory copy still applies for this session
  }
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

const snapshots = new Map<string, { raw: string; ids: string[] }>();

function snapshot(key: string): string[] {
  let raw = "[]";
  try {
    raw = localStorage.getItem(key) ?? memory.get(key) ?? "[]";
  } catch {
    raw = memory.get(key) ?? "[]";
  }
  const cached = snapshots.get(key);
  if (cached && cached.raw === raw) return cached.ids;
  const ids = read(key);
  snapshots.set(key, { raw, ids });
  return ids;
}

const EMPTY: string[] = [];

export function useReadState(key: string | null) {
  const ids = useSyncExternalStore(
    subscribe,
    () => (key ? snapshot(key) : EMPTY),
    () => EMPTY,
  );
  const markRead = useCallback(
    (newIds: string[]) => {
      if (!key) return;
      const current = read(key);
      write(key, [...current, ...newIds.filter((id) => !current.includes(id))]);
    },
    [key],
  );
  return { readIds: ids, markRead };
}
