import { useCallback, useState } from 'react';
import type { Dispatch, SetStateAction } from 'react';

const pageStateCache = new Map<string, unknown>();

export function hasCachedPageState(scope: string, key: string): boolean {
  return pageStateCache.has(`${scope}:${key}`);
}

export function useCachedPageState<T>(
  scope: string,
  key: string,
  initialValue: T | (() => T),
): [T, Dispatch<SetStateAction<T>>] {
  const cacheKey = `${scope}:${key}`;
  const [value, setValue] = useState<T>(() => {
    if (pageStateCache.has(cacheKey)) {
      return pageStateCache.get(cacheKey) as T;
    }
    const resolved = typeof initialValue === 'function'
      ? (initialValue as () => T)()
      : initialValue;
    pageStateCache.set(cacheKey, resolved);
    return resolved;
  });

  const setCachedValue = useCallback<Dispatch<SetStateAction<T>>>((nextValue) => {
    setValue((currentValue) => {
      const resolved = typeof nextValue === 'function'
        ? (nextValue as (current: T) => T)(currentValue)
        : nextValue;
      pageStateCache.set(cacheKey, resolved);
      return resolved;
    });
  }, [cacheKey]);

  return [value, setCachedValue];
}

export function clearCachedPageState(scope: string): void {
  const prefix = `${scope}:`;
  for (const key of pageStateCache.keys()) {
    if (key.startsWith(prefix)) pageStateCache.delete(key);
  }
}
