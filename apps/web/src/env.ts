import { defineEnvVars } from '@sveltejs/kit/env';
export const variables = defineEnvVars({
  // Unset means unprotected; an explicitly empty or misspelled value fails boot.
  DEVELOPMENT_PROTECTED: { schema: (value) => value },
  // Accounts are the only door of a protected deployment. Keep in step with the API's setting.
  ACCOUNT_ACCESS_ENABLED: { schema: (value) => value },
  // OAuth sign-in is enabled per provider; the names are validated in oauth.ts.
  SUPABASE_URL: { schema: (value) => value || '' },
  OAUTH_PROVIDERS: { schema: (value) => value || '' },
  WEB_SERVICE_SECRET: { schema: (value) => value || '' },
  API_INTERNAL_URL: { schema: (value) => value || 'http://localhost:8000' },
});
