import { Dictionary, Language } from "@/components/Types"

export const langPairList = [
    {
        code: 'ko',
        name: '한국어'
    },
    {
        code: 'en',
        name: 'English'
    },
    // {
    //     code: 'ja',
    //     name: '日本語'
    // },
    // {
    //     code: 'zh-CN',
    //     name: '中国语（简体）'
    // },
    // {
    //     code: 'zh-TW',
    //     name: '中國語（繁體）'
    // },
    // {
    //     code: 'th',
    //     name: 'ภาษาไทย'
    // },
    // {
    //     code: 'fr',
    //     name: 'Français'
    // },
    // {
    //     code: 'es',
    //     name: 'Español'
    // }
]



/**
 * RFC 4180 CSV parser. Handles quoted fields, escaped quotes ("") and commas or
 * newlines inside quotes. `public/translations.csv` is normalized to this format —
 * the old homegrown `\,` escape is gone.
 */
export const parseCsv = (text: string): string[][] => {
    const rows: string[][] = [];
    let row: string[] = [];
    let field = '';
    let inQuotes = false;

    for (let i = 0; i < text.length; i++) {
        const char = text[i];

        if (inQuotes) {
            if (char === '"') {
                if (text[i + 1] === '"') { field += '"'; i++; }
                else inQuotes = false;
            } else {
                field += char;
            }
            continue;
        }

        if (char === '"') inQuotes = true;
        else if (char === ',') { row.push(field); field = ''; }
        else if (char === '\n') { row.push(field); field = ''; rows.push(row); row = []; }
        else if (char !== '\r') field += char;
    }

    if (field.length > 0 || row.length > 0) { row.push(field); rows.push(row); }
    return rows.filter(r => r.length > 1 || r[0] !== '');
}

export const buildDictionary = (csvText: string): Dictionary => {
    const rows = parseCsv(csvText);
    const dictionary: Dictionary = {};
    if (rows.length === 0) return dictionary;

    const languageCodes = rows[0];

    for (let i = 1; i < rows.length; i++) {
        const row = rows[i];
        const tsx = row[0];
        if (!tsx) continue;

        const entry: { [key: string]: string } = {};
        for (let j = 1; j < languageCodes.length; j++) {
            entry[languageCodes[j]] = row[j] ?? '';
        }

        dictionary[tsx] = entry;
    }

    return dictionary;
}

const phrases = async (): Promise<Dictionary> => {
    try {
        const response = await fetch(`/translations.csv`);
        const csvText = await response.text();
        return buildDictionary(csvText);
    } catch (error) {
        console.error("Error retrieving dictionary", error);
        throw new Error(`Error retrieving dictionary, ${error}`);
    }
}

export default phrases

export const phrase = (dictionary: Dictionary, variable: string, language: Language) => {
    try  {
        if (Object.keys(dictionary).length != 0) {
            const result = dictionary[variable][language];
            if (result) {
                return result;
            } else {
                return dictionary[variable]['en']; // default to english if translation is not found
            }
        }
        return "";
    } catch {
        return "";
    }
}

export const code_to_lang = (iso_code: string) => {
    if (iso_code == 'ko') {
        return 'korean';
    } else if (iso_code =='en') {
        return 'english';
    } else if (iso_code == 'ja') {
        return 'japanese';
    } else if (iso_code == 'zh-CN') {
        return 'chineseSimplified';
    } else if (iso_code == 'zh-TW') {
        return 'chineseTraditional';
    } else if (iso_code == 'th') {
        return 'thai';
    } else if (iso_code == 'id') {
        return 'indonesian';
    } else if (iso_code == 'vi') {
        return 'vietnamese';
    } else if (iso_code == 'ar') {
        return 'arabic';
    } else if (iso_code == 'fr') {
        return 'french';
    } else if (iso_code == 'es') {
        return 'spanish';
    } else {
        return '';
    }
}

export async function getCountryFromIP() {
    try {
        // Using ip-api.com's free endpoint
        const response = await fetch(`/api/get_country`);
        if (!response.ok) {
            throw new Error("Failed to fetch country info");
        }
        const data = await response.json();
        return data; // Returns two-letter country code (e.g., 'US', 'JP', 'KR')
    } catch (error) {
        console.error('Error getting country from IP:', error);
        return null;
    }
}