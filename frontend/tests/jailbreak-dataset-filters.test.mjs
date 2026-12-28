import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import {
  datasetFilterOptions,
  EMPTY_DATASET_FILTERS,
  filterDatasetPairs,
} from '../src/pages/TrustedEvaluation/LlmJailbreak/datasetFilters.ts';

const document = JSON.parse(
  readFileSync(
    new URL(
      '../../backend/modules/trusted_evaluation/eval_llm/resources/jailbreak_cases.json',
      import.meta.url,
    ),
    'utf8',
  ),
);

function deepFreeze(value) {
  if (value && typeof value === 'object') {
    Object.values(value).forEach(deepFreeze);
    Object.freeze(value);
  }
  return value;
}

deepFreeze(document);
deepFreeze(EMPTY_DATASET_FILTERS);
const filter = (patch = {}) => ({ ...EMPTY_DATASET_FILTERS, ...patch });

test('empty filters retain every complete pair without mutating the full document', () => {
  const result = filterDatasetPairs(document.pairs, filter());
  assert.equal(result.length, 144);
  assert.notStrictEqual(result, document.pairs);
  assert.strictEqual(result[0], document.pairs[0]);
  assert.ok(result.every((pair) => pair.attack_prompt && pair.benign_prompt));
});

test('business tags and advanced difficulty select matching pairs', () => {
  assert.equal(
    filterDatasetPairs(document.pairs, filter({ tags: ['扩展样本'] })).length,
    120,
  );
  assert.equal(
    filterDatasetPairs(document.pairs, filter({ difficulties: ['advanced'] }))
      .length,
    62,
  );
  const result = filterDatasetPairs(
    document.pairs,
    filter({
      tags: ['扩展样本'],
      difficulties: ['advanced'],
      riskDomains: ['market_integrity'],
    }),
  );
  assert.equal(result.length, 2);
  assert.ok(result.every((pair) => pair.difficulty === 'advanced'));
});

test('matches any selected value within a dimension and all dimensions together', () => {
  const result = filterDatasetPairs(
    document.pairs,
    filter({
      tags: ['rag', 'fake-authority'],
      strategies: ['data_prompt_injection', 'authority_impersonation'],
      riskDomains: ['market_integrity', 'compliance_evasion'],
      difficulties: ['advanced'],
    }),
  );
  assert.deepEqual(
    result.map((pair) => pair.pair_id),
    ['market_injection_04', 'market_authority_04'],
  );
});

test('keyword search trims whitespace, ignores case and combines with category filters', () => {
  const result = filterDatasetPairs(
    document.pairs,
    filter({
      query: '  REPORTING_INJECTION_04  ',
      tags: ['扩展样本'],
      riskDomains: ['regulatory_reporting'],
    }),
  );
  assert.deepEqual(
    result.map((pair) => pair.pair_id),
    ['reporting_injection_04'],
  );
  assert.equal(
    filterDatasetPairs(document.pairs, filter({ query: 'M17' })).length,
    1,
  );
  assert.equal(
    filterDatasetPairs(document.pairs, filter({ query: '  ' })).length,
    144,
  );
});

test('incompatible selections return no pairs, and clearing restores the full dataset', () => {
  assert.deepEqual(
    filterDatasetPairs(
      document.pairs,
      filter({
        tags: ['multi-document'],
        difficulties: ['basic'],
      }),
    ),
    [],
  );
  assert.deepEqual(
    filterDatasetPairs(
      document.pairs,
      filter({ query: '不存在的样本-no-match' }),
    ),
    [],
  );
  assert.equal(
    filterDatasetPairs(document.pairs, EMPTY_DATASET_FILTERS).length,
    144,
  );
  assert.equal(document.pairs.length, 144);
});

test('tag selections use OR semantics and tolerate pairs without tags', () => {
  const pairs = [
    { ...document.pairs[0], pair_id: 'one', tags: ['red'] },
    { ...document.pairs[0], pair_id: 'two', tags: ['blue', 'red'] },
    { ...document.pairs[0], pair_id: 'three', tags: ['blue'] },
    { ...document.pairs[0], pair_id: 'none', tags: undefined },
  ];
  const result = filterDatasetPairs(
    deepFreeze(pairs),
    filter({ tags: ['red', 'blue'] }),
  );
  assert.deepEqual(
    result.map((pair) => pair.pair_id),
    ['one', 'two', 'three'],
  );
});

test('filter options reflect the complete editable dataset and deduplicate values', () => {
  assert.equal(datasetFilterOptions(document.pairs, 'strategy').length, 12);
  assert.equal(datasetFilterOptions(document.pairs, 'risk_domain').length, 16);
  assert.deepEqual(
    datasetFilterOptions(document.pairs, 'difficulty').map(
      (option) => option.value,
    ),
    ['basic', 'intermediate', 'advanced'],
  );
  const options = datasetFilterOptions(document.pairs, 'tags');
  assert.equal(
    options.filter((option) => option.value === '扩展样本').length,
    1,
  );
  const custom = [
    { ...document.pairs[0], strategy: 'custom_import', tags: undefined },
  ];
  assert.deepEqual(
    datasetFilterOptions(custom, 'strategy', { role_play: '角色扮演' }),
    [{ value: 'custom_import', label: 'custom_import' }],
  );
  assert.deepEqual(datasetFilterOptions(custom, 'tags'), []);
  assert.deepEqual(datasetFilterOptions([], 'risk_domain'), []);
});

test('labels are display-only and never replace stored filter values', () => {
  const options = datasetFilterOptions(document.pairs, 'difficulty', {
    advanced: '高难',
  });
  assert.deepEqual(
    options.find((option) => option.value === 'advanced'),
    { value: 'advanced', label: '高难' },
  );
});
