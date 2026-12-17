import { defineStore } from 'pinia'
import { get } from '../api/http'
import type { Version } from '../types'

export const useMetaStore = defineStore('meta', {
  state: () => ({
    versions: [] as Version[],
    current: null as Version | null,
    loaded: false
  }),
  getters: {
    year: (s) => s.current?.year ?? 2027,
    ver: (s) => s.current?.ver ?? 1,
    params: (s) => s.current
  },
  actions: {
    async load() {
      if (this.loaded) return
      const d = await get<{ items: Version[] }>('/meta/versions')
      this.versions = d.items
      this.current = d.items[0] ?? null
      this.loaded = true
    },
    async reload() {
      // 运行库被切换（data/use）后强制重新拉取版本参数，避免沿用旧缓存
      this.loaded = false
      await this.load()
    },
    select(year: number, ver: number) {
      this.current = this.versions.find((v) => v.year === year && v.ver === ver) ?? this.current
    }
  }
})