// Node 22.6+ 在 frontend 目录执行 node --experimental-strip-types --test tests/useAsync.test.mjs
import assert from 'node:assert/strict'
import test from 'node:test'
import { useAsync } from '../src/composables/useAsync.ts'

function pendingRequests() {
  const calls = []
  const request = useAsync((isCurrent) => {
    const call = Promise.withResolvers()
    calls.push({ ...call, isCurrent })
    return call.promise
  })
  return { calls, request }
}

test('新运行先返回，旧运行的结果不能覆盖它', async () => {
  const { calls, request } = pendingRequests()
  const old = request.run()
  const current = request.run()
  calls[1].resolve('R2')
  assert.equal(await current, 'R2')
  calls[0].resolve('R1')
  assert.equal(await old, null)
  assert.equal(request.data.value, 'R2')
  assert.equal(request.loading.value, false)
})

test('旧请求失败不会结束新请求的加载状态，也不会显示旧错误', async () => {
  const { calls, request } = pendingRequests()
  const old = request.run()
  const current = request.run()
  calls[0].reject(new Error('R1'))
  await old
  assert.equal(request.loading.value, true)
  assert.equal(request.error.value, null)
  calls[1].reject(new Error('R2'))
  await current
  assert.equal(request.error.value.message, 'R2')
  assert.equal(request.loading.value, false)
})

test('切换运行后即使没有立即查询，旧响应也不能回填', async () => {
  const { calls, request } = pendingRequests()
  const first = request.run()
  calls[0].resolve('R1')
  await first
  const page = request.run()
  request.reset()
  assert.equal(calls[1].isCurrent(), false)
  assert.equal(request.data.value, null)
  calls[1].resolve('R1 page 2')
  await page
  assert.equal(request.data.value, null)
  assert.equal(request.loading.value, false)
})
