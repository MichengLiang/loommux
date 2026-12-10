import assert from 'node:assert/strict'
import test from 'node:test'
import { mediaKind, sizeText } from '../live/media.ts'

test('the media type alone decides how a content is shown', () => {
  assert.equal(mediaKind('image/png'), 'image')
  assert.equal(mediaKind('image/svg+xml'), 'image')
  assert.equal(mediaKind('audio/mpeg'), 'audio')
  assert.equal(mediaKind('video/mp4'), 'video')
  assert.equal(mediaKind('application/pdf'), 'download')
  // 只认顶层类型：子类型里写着 image 的不是图片。
  assert.equal(mediaKind('application/image'), 'download')
})

test('sizes read in binary units with at most three significant digits', () => {
  assert.equal(sizeText(0), '0 B')
  assert.equal(sizeText(1023), '1023 B')
  assert.equal(sizeText(1536), '1.5 KB')
  assert.equal(sizeText(12_345), '12.1 KB')
  assert.equal(sizeText(200 * 1024 * 1024), '200 MB')
})
