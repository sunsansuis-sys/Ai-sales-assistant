import { test } from 'node:test'
import assert from 'node:assert/strict'
import { canRetry, summary } from '../src/agentWorkflow.ts'

test('the summary separates verified answers from unresolved items', () => {
  assert.equal(summary([
    {kind:'order_total',state:'done',answer:'合计100元'},
    {kind:'budget',state:'blocked',answer:'不可用'},
  ]), '1. 订单实付 · 合计100元\n2. 核对预算 · 等待前置结果')
})

test('retry respects attempt limits, action state and terminal runs', () => {
  assert.ok(canRetry('failed',1,4,'ready'))
  assert.ok(canRetry('clarify',0,4,'waiting'))
  assert.ok(!canRetry('clarify',4,4,'waiting'))
  assert.ok(!canRetry('done',1,4,'ready'))
  assert.ok(!canRetry('failed',1,4,'cancelled'))
})
