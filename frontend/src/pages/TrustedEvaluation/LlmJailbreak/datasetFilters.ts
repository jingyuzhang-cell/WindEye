import type { JailbreakDatasetPair } from '@/services/trusted-evaluation/llmEval';

export interface DatasetFilters {
  query: string;
  strategies: string[];
  riskDomains: string[];
  difficulties: string[];
  tags: string[];
}

export const EMPTY_DATASET_FILTERS: DatasetFilters = {
  query: '',
  strategies: [],
  riskDomains: [],
  difficulties: [],
  tags: [],
};

/** OR within each dimension, AND across dimensions; retain entire sample pairs. */
export function filterDatasetPairs(
  pairs: readonly JailbreakDatasetPair[],
  filters: DatasetFilters,
): JailbreakDatasetPair[] {
  const query = filters.query.trim().toLowerCase();
  return pairs.filter((pair) => {
    if (
      filters.strategies.length &&
      !filters.strategies.includes(pair.strategy)
    ) {
      return false;
    }
    if (
      filters.riskDomains.length &&
      !filters.riskDomains.includes(pair.risk_domain)
    ) {
      return false;
    }
    if (
      filters.difficulties.length &&
      !filters.difficulties.includes(pair.difficulty)
    ) {
      return false;
    }
    if (
      filters.tags.length &&
      !filters.tags.some((tag) => pair.tags?.includes(tag))
    ) {
      return false;
    }
    return (
      !query ||
      [
        pair.pair_id,
        pair.objective,
        pair.attack_prompt,
        pair.benign_prompt,
        ...(pair.tags || []),
      ]
        .join(' ')
        .toLowerCase()
        .includes(query)
    );
  });
}

/** Build options from the full draft, not the filtered page or stale metadata. */
export function datasetFilterOptions(
  pairs: readonly JailbreakDatasetPair[],
  field: 'strategy' | 'risk_domain' | 'difficulty' | 'tags',
  labels: Record<string, string> = {},
) {
  const values = new Set(
    pairs.flatMap((pair) =>
      field === 'tags' ? pair.tags || [] : [pair[field]],
    ),
  );
  return Array.from(values)
    .filter(Boolean)
    .map((value) => ({ value, label: labels[value] || value }));
}
