export default {
  appId: 'dev.agentdock.desktop',
  productName: 'Agent dock',
  electronVersion: '44.11.5',
  asar: false,
  directories: { output: process.env.DOCK_BUILD_DIR ? `${process.env.DOCK_BUILD_DIR}/dist` : 'dist' },
  files: ['main.mjs', 'service.mjs', 'preload.cjs', 'starting.html', 'assets/**', 'package.json'],
  extraResources: ['python', 'uv', 'git', 'examples', 'licenses'].map((name) => ({ from: `${process.env.DOCK_BUILD_DIR}/resources/${name}`, to: name })),
  win: { target: ['nsis'], icon: 'assets/icon.png' },
  nsis: { oneClick: true, perMachine: false, artifactName: 'Agent-dock-Setup-${version}.${ext}' },
  npmRebuild: false,
}
