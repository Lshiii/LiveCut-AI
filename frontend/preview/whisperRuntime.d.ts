// Single-thread build. No shared memory, COOP/COEP headers or WebGPU required.
declare module '@fugood/node-whisper-wasm/wasm/whisper-node.js' {
  type Result<T> = { ok: false } | ({ ok: true } & T)
  type Segment = { t0: number | bigint; t1: number | bigint; text: string }
  export default function load(options: {
    print: () => void
    printErr: () => void
  }): Promise<{
    FS: { writeFile(path: string, bytes: Uint8Array): void; unlink(path: string): void }
    __wasm_init_whisper(path: string, gpu: false, flash: false, dtw: '', top: -1): Promise<Result<{ id: number }>>
    __wasm_transcribe(id: number, audio: Float32Array, options: {
      maxThreads: 1; language: string; temperature: 0; temperatureInc: 0; bestOf: 1; beamSize: 1
    }): Promise<Result<{ segments: Segment[] }>>
  }>
}
