/** What Playwright turns off itself. The browser only heeds the last `--disable-features`, so ours names these again. */
export const OFF_IN_PLAYWRIGHT = [
  'AvoidUnnecessaryBeforeUnloadCheckSync', 'DestroyProfileOnBrowserClose', 'HttpsUpgrades', 'HttpsFirstBalancedModeAutoEnable', 'LensOverlay', 'MediaRouter',
  'PaintHolding', 'SuppressFullscreenFromUnfocusedView', 'ThirdPartyStoragePartitioning', 'AvoidCorsURLLoaderRestartOnRedirect', 'TcpPortRandomizationWin',
  'OptimizationHints', 'NetworkTimeServiceQuerying', 'AimEnabled', 'PreconnectToSearch', 'msForceBrowserSignIn', 'msEdgeUpdateLaunchServicesPreferredVersion',
]

/** What no picture shows, but what starts a process for each new context: the suggestions of the address bar, and a page kept ready
 * for the next address. Without them, a drawing takes about a sixth less processor time. */
const NOT_SHOWN = ['WebUIOmniboxPopup', 'SpareRendererForSitePerProcess']

export const SWITCHES = [
  '--disable-gpu',
  '--disable-partial-raster', // drawing only a part again makes round corners differ by 1, depending on the timing
  `--disable-features=${[...OFF_IN_PLAYWRIGHT, ...NOT_SHOWN].join(',')}`,
]
