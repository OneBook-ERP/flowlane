import { createRouter, createWebHistory } from 'vue-router'

// Flowlane SPA routes (base /flowlane). Route paths/names are FIXED (see
// CONVENTIONS.md) — UI step U2 changed what they render, not the contract:
// `ClientWorkspace` is now the full unified workspace shell (tree rail +
// breadcrumb top bar + inline map editor via `?map=`), and `Editor` is a
// deep-link resolver that redirects a bare `/m/:map` into that shell.
const routes = [
  {
    path: '/',
    name: 'Home',
    component: () => import('@/pages/HomePage.vue'),
  },
  {
    path: '/c/:client',
    name: 'ClientWorkspace',
    component: () => import('@/pages/ClientWorkspace.vue'),
    props: true,
  },
  {
    path: '/m/:map',
    name: 'Editor',
    component: () => import('@/pages/MapEditor.vue'),
    props: true,
  },
  {
    path: '/intel',
    name: 'IntelHome',
    component: () => import('@/intel/pages/IntelHome.vue'),
  },
  {
    path: '/intel/cycle/:cycle',
    name: 'IntelCycle',
    component: () => import('@/intel/pages/CycleExplorer.vue'),
    props: true,
  },
  {
    path: '/intel/doctype/:doctype',
    name: 'IntelDoctype',
    component: () => import('@/intel/pages/DoctypeLifecycle.vue'),
    props: true,
  },
  {
    path: '/intel/design/:map',
    name: 'IntelDesign',
    component: () => import('@/intel/pages/DesignEditor.vue'),
    props: true,
  },
  {
    path: '/intel/design/:map/register',
    name: 'IntelRegister',
    component: () => import('@/intel/pages/RequirementRegister.vue'),
    props: true,
  },
  {
    path: '/intel/design/:map/inventories',
    name: 'IntelInventories',
    component: () => import('@/intel/pages/CatalogInventories.vue'),
    props: (route) => ({ map: route.params.map, tab: route.query.tab || 'settings' }),
  },
  {
    path: '/intel/design/:map/tests',
    name: 'IntelTests',
    component: () => import('@/intel/pages/AcceptanceTests.vue'),
    props: true,
  },
  {
    path: '/intel/design/:map/uat',
    name: 'IntelUat',
    component: () => import('@/intel/pages/UatRuns.vue'),
    props: true,
  },
  {
    path: '/intel/design/:map/audit',
    name: 'IntelAudit',
    component: () => import('@/intel/pages/AuditView.vue'),
    props: true,
  },
  {
    path: '/intel/design/:map/:view(client|builder)',
    name: 'IntelDocument',
    component: () => import('@/intel/pages/CycleDocument.vue'),
    props: (route) => ({ map: route.params.map, view: route.params.view, pack: route.query.pack || '' }),
  },
  {
    path: '/intel/pack/:pack',
    name: 'IntelPack',
    component: () => import('@/intel/pages/PackReview.vue'),
    props: true,
  },
  {
    path: '/intel/govern/:pack',
    name: 'IntelGovern',
    component: () => import('@/intel/pages/GovernView.vue'),
    props: true,
  },
  {
    path: '/intel/landscape',
    name: 'IntelLandscape',
    component: () => import('@/intel/pages/Landscape.vue'),
  },
  {
    path: '/intel/setup',
    name: 'IntelSetup',
    component: () => import('@/intel/pages/IntelSetup.vue'),
  },
]

export const router = createRouter({
  history: createWebHistory('/flowlane'),
  routes,
})
