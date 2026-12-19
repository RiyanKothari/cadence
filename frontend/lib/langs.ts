// The interview languages, as the backend's app/agent/langs.py defines them (Gnani speaks and hears all of these).
export const LANGS: [string, string][] = [
  ["en-IN", "English"], ["hi-IN", "Hindi / Hinglish"], ["kn-IN", "Kannada · ಕನ್ನಡ"], ["ta-IN", "Tamil · தமிழ்"],
  ["te-IN", "Telugu · తెలుగు"], ["mr-IN", "Marathi · मराठी"], ["bn-IN", "Bengali · বাংলা"],
];
const SHORT: Record<string, string> = { "en-IN": "English", "hi-IN": "Hindi", "kn-IN": "Kannada", "ta-IN": "Tamil", "te-IN": "Telugu", "mr-IN": "Marathi", "bn-IN": "Bengali" };
export const langName = (c: string) => SHORT[c] || c;
export const langList = (cs: string[]) => {
  const n = cs.map(langName);
  return n.length <= 1 ? n.join("") : `${n.slice(0, -1).join(", ")} or ${n[n.length - 1]}`;
};
