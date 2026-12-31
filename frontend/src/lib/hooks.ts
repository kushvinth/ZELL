import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import { request } from "./api";

const saved = new Map<string, { version: unknown; data: unknown }>();

/**
 * Load something, showing the last copy straight away. A new version refetches in
 * the background, so changing views or finishing a cycle never blanks the screen.
 * The same thing asked another way, such as its next page, keeps the old answer until then.
 */
export function useRequest<T>(path: string | null, version: unknown = 0) {
  const [state, setState] = useState<{
    path: string | null;
    data?: T;
    error: string;
  }>({
    path: null,
    error: "",
  });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!path) return;
    const known = saved.get(path);
    if (known) setState({ path, data: known.data as T, error: "" });
    if (known?.version === version && !attempt) return;
    const abort = new AbortController();
    request<T>(path, { signal: abort.signal })
      .then((data) => {
        saved.delete(path);
        saved.set(path, { version, data });
        if (saved.size > 60) saved.delete(saved.keys().next().value!);
        if (!abort.signal.aborted) setState({ path, data, error: "" });
      })
      .catch((error: Error) => {
        if (!abort.signal.aborted)
          setState((s) => ({
            path,
            data: s.path === path ? s.data : undefined,
            error: error.message,
          }));
      });
    return () => abort.abort();
  }, [path, version, attempt]);
  const current = state.path === path;
  const alike =
    !!path && state.path?.split("?")[0] === path.split("?")[0]
      ? state.data
      : undefined;
  const data = !path
    ? undefined
    : current
      ? state.data
      : ((saved.get(path)?.data as T | undefined) ?? alike);
  const error = path && current ? state.error : "";
  return {
    data,
    error,
    loading: !!path && !data && !error,
    /** What is on screen answers the previous question. */
    stale: !!path && !current,
    retry: useCallback(() => setAttempt((n) => n + 1), []),
  };
}

// Browsers can block storage, or run out of it. That should only cost the preference.
export function recall(key: string) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}
export function keep(key: string, text: string) {
  try {
    localStorage.setItem(key, text);
  } catch {
    // Forgotten at the next reload.
  }
}

/** State that survives a reload. */
export function useStored<T>(key: string, initial: T) {
  const [value, setValue] = useState<T>(() => {
    try {
      return JSON.parse(recall(key)!) ?? initial;
    } catch {
      return initial;
    }
  });
  useEffect(() => keep(key, JSON.stringify(value)), [key, value]);
  return [value, setValue] as const;
}

export function useMedia(query: string) {
  const [matches, setMatches] = useState(() => matchMedia(query).matches);
  useEffect(() => {
    const media = matchMedia(query);
    const update = () => setMatches(media.matches);
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, [query]);
  return matches;
}

/** An element's width, for charts that draw to fit. */
export function useWidth<E extends HTMLElement>() {
  const ref = useRef<E>(null);
  const [width, setWidth] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setWidth(el.clientWidth);
    const observer = new ResizeObserver(() => setWidth(el.clientWidth));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return [ref, width] as const;
}

export function useDebounced<T>(value: T, wait = 300) {
  const [late, setLate] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setLate(value), wait);
    return () => clearTimeout(timer);
  }, [value, wait]);
  return late;
}

/** Run something the person asked for, and keep its progress and problem on screen. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);
  const run = useCallback(async (action: () => Promise<unknown>) => {
    setBusy(true);
    setError("");
    try {
      await action();
      return true;
    } catch (problem) {
      if (alive.current && (problem as Error).name !== "AbortError")
        setError((problem as Error).message);
      return false;
    } finally {
      if (alive.current) setBusy(false);
    }
  }, []);
  return { busy, error, run, clear: useCallback(() => setError(""), []) };
}

/** Keys pressed outside a text field. */
export function useKeys(handler: (key: string, event: KeyboardEvent) => void) {
  const latest = useRef(handler);
  latest.current = handler;
  useEffect(() => {
    const listen = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement;
      if (
        event.metaKey ||
        event.ctrlKey ||
        event.altKey ||
        target.closest?.(
          "input,textarea,select,[contenteditable],dialog,[role=dialog],[role=menu]",
        )
      )
        return;
      latest.current(event.key, event);
    };
    window.addEventListener("keydown", listen);
    return () => window.removeEventListener("keydown", listen);
  }, []);
}

export const still = () =>
  matchMedia("(prefers-reduced-motion: reduce)").matches;
