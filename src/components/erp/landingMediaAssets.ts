import platformMultiTenantImg from '../../assets/images/platform_multitenant_panorama_1798329586083.jpg';
import platformOnlineLearningImg from '../../assets/images/platform_online_learning_panorama_1798329587372.jpg';
import platformAiCopilotImg from '../../assets/images/platform_ai_copilot_panorama_1798329588775.jpg';
import schoolCampusHeroImg from '../../assets/images/school_campus_hero_1798129782778.jpg';
import stemLabProgramImg from '../../assets/images/stem_lab_program_1798129785223.jpg';
import schoolLibraryHallImg from '../../assets/images/school_library_hall_1798129786036.jpg';

/**
 * Resolves logical confined `/media/<scope>/landing/<file>` URLs to bundled local high-res
 * panoramic images inside the standalone Vite preview while keeping live blob/data previews intact.
 */
export function resolvePreviewLandingMediaUrl(
  mediaUrl: string | null | undefined,
  localPreviewMap?: Record<string, string>,
): string | null {
  if (!mediaUrl) return null;
  if (localPreviewMap && localPreviewMap[mediaUrl]) {
    return localPreviewMap[mediaUrl];
  }
  if (mediaUrl.startsWith('blob:') || mediaUrl.startsWith('data:image/') || mediaUrl.startsWith('data:video/')) {
    return mediaUrl;
  }

  const lower = mediaUrl.toLowerCase();
  if (lower.includes('platform-multitenant')) return platformMultiTenantImg;
  if (lower.includes('platform-online-learning')) return platformOnlineLearningImg;
  if (lower.includes('platform-ai-copilot')) return platformAiCopilotImg;
  if (lower.includes('platform-campus-edge')) return schoolCampusHeroImg;
  if (lower.includes('stem-lab') || lower.includes('science-labs')) return stemLabProgramImg;
  if (lower.includes('library-hall')) return schoolLibraryHallImg;
  if (lower.includes('campus-panorama') || lower.includes('admissions')) return schoolCampusHeroImg;

  return schoolCampusHeroImg;
}
