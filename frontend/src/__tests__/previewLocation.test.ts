import assert from 'node:assert/strict'
import test from 'node:test'
import { previewShareUrl, readPreviewLocation } from '../../preview/previewLocation.ts'

const root = 'https://lshiii.github.io/LiveCut-AI/'

test('the trial defaults to the browser language and accepts explicit shared presets', () => {
  assert.deepEqual(readPreviewLocation(root, 'zh-TW'), { locale: 'zh-CN', caseId: 'short' })
  assert.deepEqual(readPreviewLocation(root, 'en-US'), { locale: 'en', caseId: 'short' })
  assert.deepEqual(readPreviewLocation(root + '?lang=en&case=complete', 'zh-CN'), { locale: 'en', caseId: 'complete' })
  assert.deepEqual(readPreviewLocation(root + '?lang=zh-CN&case=short', 'en-GB'), { locale: 'zh-CN', caseId: 'short' })
  assert.deepEqual(readPreviewLocation(root + '?lang=unknown&case=unrecognized', 'zh-CN'), { locale: 'zh-CN', caseId: 'short' })
})

test('the share URL retains the deployment path and only carries locale and preset', () => {
  const url = previewShareUrl(root + '?campaign=example#original', { locale: 'en', caseId: 'complete' })
  assert.equal(url, root + '?lang=en&case=complete')
  assert.deepEqual(readPreviewLocation(url, 'zh-CN'), { locale: 'en', caseId: 'complete' })
})
