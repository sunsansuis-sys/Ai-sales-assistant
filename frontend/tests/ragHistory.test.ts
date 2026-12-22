import assert from 'node:assert/strict'
import { test } from 'node:test'
import { originalTurn, priorQuestions } from '../src/ragHistory.ts'

const user = (content: string) => ({ role: 'user', content })
const answer = { role: 'assistant', content: '不要作为证据' }

test('only six recent user questions, with feedback and calculations excluded', () => {
  const messages = [...Array.from({ length: 8 }, (_, i) => user(String(i))), answer,
    user('[优化反馈] 改写'), user('算运费'), { ...answer, retrieval: { mode: 'tools' } }]
  assert.deepEqual(priorQuestions(messages), ['2','3','4','5','6','7'])
})

test('revising an earlier reply uses only earlier turns, even on repeated feedback', () => {
  const messages = [user('AX-10'), answer, user('能退吗'), answer, user('AX-11'), answer,
    user('[优化反馈] 明确条件'), { ...answer, origin: 2 }]
  assert.equal(originalTurn(messages, 3), 2)
  assert.equal(originalTurn(messages, 7), 2)
  assert.deepEqual(priorQuestions(messages, 2), ['AX-10'])
})
