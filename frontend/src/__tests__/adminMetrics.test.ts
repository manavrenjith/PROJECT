import test from 'node:test';
import assert from 'node:assert/strict';
import {
  formatSuccessRate,
  formatCount,
  formatSum,
  formatPercentRatio,
  formatFixed,
} from '../utils/adminMetrics';

test('formatSuccessRate handles 0..1 ratio, 0..100 percentage, and invalid inputs', () => {
  assert.equal(formatSuccessRate(0.95), '95.0%');
  assert.equal(formatSuccessRate(1), '100.0%');
  assert.equal(formatSuccessRate(0), '0.0%');
  assert.equal(formatSuccessRate(95), '95.0%');
  assert.equal(formatSuccessRate(undefined), '-');
  assert.equal(formatSuccessRate(null), '-');
  assert.equal(formatSuccessRate(Number.NaN), '-');
  assert.equal(formatSuccessRate(Number.POSITIVE_INFINITY), '-');
  assert.equal(formatSuccessRate(-0.2), '-');
});

test('formatCount, formatSum, formatPercentRatio, and formatFixed never return NaN', () => {
  assert.equal(formatCount(undefined), '-');
  assert.equal(formatCount(Number.NaN), '-');
  assert.equal(formatCount(42), '42');

  assert.equal(formatSum(undefined, undefined), '-');
  assert.equal(formatSum(3, undefined), '3');
  assert.equal(formatSum(4, 5), '9');

  assert.equal(formatPercentRatio(undefined, 10), '-');
  assert.equal(formatPercentRatio(5, 0), '-');
  assert.equal(formatPercentRatio(18, 20), '90%');

  assert.equal(formatFixed(undefined, 3), '-');
  assert.equal(formatFixed(Number.NaN, 1), '-');
  assert.equal(formatFixed(0.8424, 3), '0.842');
});
