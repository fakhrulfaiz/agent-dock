/** A TCP proxy that can cut what passes through it: `node proxy.mjs <listen> <target>`, or `proxy()` from a test. */

import { createConnection, createServer } from 'node:net'

export async function proxy(target, listen = 0) {
  const sockets = new Set()
  const server = createServer((client) => {
    const upstream = createConnection(target, '127.0.0.1')
    for (const socket of [client, upstream]) {
      sockets.add(socket)
      socket.on('error', () => {}).on('close', () => { sockets.delete(socket); client.destroy(); upstream.destroy() })
    }
    client.pipe(upstream).pipe(client)
  })
  await new Promise(resolve => server.listen(listen, '127.0.0.1', resolve))
  return {
    port: server.address().port,
    cut: () => { for (const socket of sockets) socket.destroy() },
    close: () => { server.close(); for (const socket of sockets) socket.destroy() },
  }
}

if (process.argv[1]?.endsWith('proxy.mjs')) {
  const running = await proxy(Number(process.argv[3]), Number(process.argv[2]))
  process.on('SIGUSR1', () => { running.cut(); console.log('cut') })
}
