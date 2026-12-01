/** Per-browser display preferences. Nothing here touches the voice session. */

const LANGUAGE_KEY = 'sarjy-language';

export function storeLanguage(arabic: boolean) {
  localStorage.setItem(LANGUAGE_KEY, arabic ? 'ar' : 'en');
}
