import { test } from 'node:test'
import assert from 'node:assert/strict'
import { difference, issueScope } from '../src/dataQuality.ts'

test('no denominator is not a zero rate', () => {
  assert.equal(difference(0, null), '暂无可比数据')
  assert.equal(difference(null, 1), '暂无可比数据')
  assert.equal(difference(0, 0), '与上期持平')
  assert.equal(difference(.25, .5), '-25.0 个百分点')
  assert.equal(difference(2/3, 0), '+66.7 个百分点')
})

test('keep the exact server time window when drilling into an issue', () => {
  const cohort = { from_ts: 10, before_ts: 20, other: 'ignored' }
  assert.deepEqual(issueScope(cohort, 'failed'), { issue: 'failed', from_ts: 10, before_ts: 20 })
})
