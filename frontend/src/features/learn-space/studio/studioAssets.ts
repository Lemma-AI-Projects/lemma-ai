/**
 * Learn Space Studio 静态资产路径常量。
 *
 * 所有插画来自迁移包的 `src/assets/images/*.jpg`，已压缩转存为 WebP 放在
 * `frontend/public/assets/learn-space/`；内部规划 PDF 等无关大文件已剔除。
 * 组件内禁止再写 `/src/assets/...` 或 `/assets/aistudio/...` 路径。
 */
export const STUDIO_ASSET_BASE = '/assets/learn-space'

export const studioAssets = {
  // Bento · 磨砂插画
  bentoApSeminar: `${STUDIO_ASSET_BASE}/bento_ap_seminar_matte_1797510070451.webp`,
  bentoElectromagnetism: `${STUDIO_ASSET_BASE}/bento_electromagnetism_matte_1797510075274.webp`,
  bentoLinearAlgebra: `${STUDIO_ASSET_BASE}/bento_linear_algebra_matte_1797510071500.webp`,
  bentoMetacognition: `${STUDIO_ASSET_BASE}/bento_metacognition_matte_1797510070471.webp`,
  bentoPositivePsych: `${STUDIO_ASSET_BASE}/bento_positive_psych_matte_1797510073812.webp`,
  bentoSystemsThinking: `${STUDIO_ASSET_BASE}/bento_systems_thinking_matte_1797510073784.webp`,

  // 水粉插画
  gouacheAbstractStudio: `${STUDIO_ASSET_BASE}/gouache_abstract_studio_1796015851785.webp`,
  gouacheCafeEspanol: `${STUDIO_ASSET_BASE}/gouache_cafe_espanol_1796015850258.webp`,
  gouacheEveningStudy: `${STUDIO_ASSET_BASE}/gouache_evening_study_1796015851438.webp`,
  gouacheLinearAlgebra: `${STUDIO_ASSET_BASE}/gouache_linear_algebra_1796015850313.webp`,
  gouacheMacondoWindow: `${STUDIO_ASSET_BASE}/gouache_macondo_window_1796015850608.webp`,

  // Grid 封面
  gridExploreCrossDomain: `${STUDIO_ASSET_BASE}/grid_explore_cross_domain_1797512829409.webp`,
  gridExploreInquiryOrb: `${STUDIO_ASSET_BASE}/grid_explore_inquiry_orb_1797512826719.webp`,
  gridGoalMadridCafe: `${STUDIO_ASSET_BASE}/grid_goal_madrid_cafe_1797512828660.webp`,
  gridGoalSubjunctivePrism: `${STUDIO_ASSET_BASE}/grid_goal_subjunctive_prism_1797512829032.webp`,
  gridLatinAlbumCover: `${STUDIO_ASSET_BASE}/grid_latin_album_cover_1796017421947.webp`,
  gridMacondoBookCover: `${STUDIO_ASSET_BASE}/grid_macondo_book_cover_1796017421743.webp`,
  gridNostalgiaChairs: `${STUDIO_ASSET_BASE}/grid_nostalgia_chairs_1796017422181.webp`,
  gridReflectionCoast: `${STUDIO_ASSET_BASE}/grid_reflection_coast_1796017422995.webp`,
  gridVelvetThoughts: `${STUDIO_ASSET_BASE}/grid_velvet_thoughts_1796017422742.webp`,

  // 品牌
  logo: `${STUDIO_ASSET_BASE}/lemma_logo_848be642.png`,
} as const

export type StudioAssetKey = keyof typeof studioAssets
