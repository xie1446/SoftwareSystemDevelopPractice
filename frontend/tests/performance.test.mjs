import assert from 'node:assert/strict'
import test from 'node:test'
import { shallowRef } from 'vue'
import { get, put } from '../src/api/http.ts'
import { useTablePage } from '../src/composables/useTablePage.ts'

test('计划分页覆盖末页，换数据后自动回到首页', () => {
  const source = shallowRef(Array.from({ length: 16686 }, (_, i) => i))
  const { rows, page } = useTablePage(() => source.value)
  assert.equal(rows.value.length, 50)
  page.value = 334
  assert.equal(rows.value.length, 36)
  assert.equal(rows.value.at(-1), 16685)
  source.value = [1, 2]
  assert.equal(page.value, 1)
  assert.deepEqual(rows.value, [1, 2])
})

test('报表合并并发请求，按运行隔离，写入后失效，失败可重试', async t => {
  let calls = 0
  t.mock.method(globalThis, 'fetch', async () => Response.json(++calls))
  const read = (run_id = 1) => get('/stats/overview', { run_id })
  assert.deepEqual(await Promise.all([read(), read()]), [1, 1])
  assert.equal(await read(2), 2)
  assert.equal(await read(), 1)
  await put('/plans/1', {})
  assert.equal(await read(), 4)
  fetch.mock.mockImplementationOnce(async () => Response.json({}, { status: 500 }))
  await assert.rejects(read(3))
  assert.equal(await read(3), 5)
})
