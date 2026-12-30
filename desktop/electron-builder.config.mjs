export default {
  appId: 'dev.agentdock.desktop',
  productName: 'Agent dock',
  electronVersion: '44.11.5',
  asar: false,
  directories: { output: process.env.DOCK_BUILD_DIR ? `${process.env.DOCK_BUILD_DIR}/dist` : 'dist' },
  files: ['main.mjs', 'service.mjs', 'workspace.mjs', 'preload.cjs', 'starting.html', 'setup.html', 'setup.js', 'assets/**', 'package.json'],
  extraResources: ['python', 'uv', 'git', 'examples', 'licenses'].map((name) => ({ from: `${process.env.DOCK_BUILD_DIR}/resources/${name}`, to: name })),
  win: { target: ['nsis'], icon: 'assets/icon.png' },
  // It asks where the program goes. The app itself asks where the agents go, when it starts for the first time.
  nsis: { packElevateHelper: false, oneClick: false, perMachine: false, allowElevation: false, allowToChangeInstallationDirectory: true, artifactName: 'Agent-dock-Setup-${version}.${ext}' },
  npmRebuild: false,
}
