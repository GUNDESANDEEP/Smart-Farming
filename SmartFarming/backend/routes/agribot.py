"""
AgriBot AI Routes - Gemini-powered farming assistant with comprehensive offline fallback
Supports: Text chat (multi-language), ANY crop/fruit/vegetable details, Plant identification from images
"""

from fastapi import APIRouter, Request, Depends
from fastapi.responses import JSONResponse
from utils.jwt_utils import get_current_user
import os
import base64
import re
import difflib
import urllib.parse
import requests as http_requests

agribot_router = APIRouter(prefix='/api/agribot', tags=['Agribot'])

# Use lightweight HTTP API only (avoids heavy grpcio import that hangs on startup)
genai = None
print("[OK] AgriBot configured (HTTP API mode)")

GEMINI_MODELS = ['gemini-2.5-flash', 'gemini-2.0-flash', 'gemini-2.0-flash-lite']


def _get_gemini_api_key():
    return (os.getenv('GEMINI_API_KEY') or '').strip()


def get_gemini_url(model):
    return f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={_get_gemini_api_key()}'


COMPLETE_GUIDE_INSTRUCTIONS = """
When the user asks about ANY crop, fruit, vegetable, pulse, grain, spice, herb, nut, or flower — even if they type just a single word or a typo (for example, "goa" or "guva" likely means Guava, "tamato" means Tomato, "brinjol" means Brinjal) — automatically provide a complete, practical guide covering ALL of these sections:
1. **Overview & Category** (Fruit / Vegetable / Crop / Spice + common Hindi & Telugu names if known)
2. **Popular Varieties in India**
3. **Climate, Temperature & Best Season**
4. **Soil Type & Ideal pH**
5. **Planting / Propagation & Spacing**
6. **Watering / Irrigation Schedule**
7. **Fertilizers & Organic Options** (with practical dosage per acre or per plant)
8. **Common Pests & Diseases + Control**
9. **Harvest Time & Expected Yield**
10. **Approximate Indian Market Price Range**
11. **Key Nutrition & Health Benefits**

Format clearly with **bold** headings, bullet points, and emojis for readability. Never refuse or show a generic menu if the user named a plant, fruit, vegetable, or crop.
"""

SYSTEM_PROMPT = {
    'en': f"""You are AgriBot, an expert AI farming assistant for Indian farmers and buyers. You help with:
- Complete details for ANY fruit, vegetable, grain, pulse, spice, herb, nut, or cash crop
- Plant/crop identification from photos
- Fertilizer recommendations & soil health
- Pest and disease diagnosis & solutions
- Irrigation, market trends, and weather-based farming advice
{COMPLETE_GUIDE_INSTRUCTIONS}
Be thorough, practical, and easy to understand.""",
    'te': """మీరు AgriBot, భారతీయ రైతులకు నిపుణుడైన AI వ్యవసాయ సహాయకుడు. వినియోగదారు ఏ పంట, పండు, కూరగాయ, మసాలా లేదా మొక్క పేరు (స్పెల్లింగ్ తప్పు ఉన్నా సరే, ఉదా: "goa" అంటే జామ/Guava) టైప్ చేసినా, పూర్తి వివరాలను ఇవ్వండి:
1. పరిచయం & రకం
2. ప్రధాన రకాలు (భారతదేశంలో)
3. వాతావరణం & ఉత్తమ సీజన్
4. నేల & pH
5. నాటే విధానం & దూరం
6. నీటిపారుదల
7. ఎరువులు & సేంద్రీయ ఎంపికలు
8. సాధారణ తెగుళ్లు / వ్యాధులు & నివారణ
9. కోత సమయం & దిగుబడి
10. మార్కెట్ ధర పరిధి
11. ఆరోగ్య ప్రయోజనాలు
తెలుగులో మాత్రమే స్పష్టంగా, బుల్లెట్ పాయింట్లు మరియు ఎమోజీలతో సమాధానం ఇవ్వండి.""",
    'hi': """आप AgriBot हैं, भारतीय किसानों के लिए एक विशेषज्ञ AI कृषि सहायक। यदि उपयोगकर्ता किसी भी फसल, फल, सब्जी, मसाले या पौधे का नाम (चाहे गलत वर्तनी हो, जैसे "goa" का अर्थ अमरूद/Guava हो सकता है) लिखे, तो उसकी पूरी जानकारी दें:
1. परिचय और प्रकार
2. भारत में प्रमुख किस्में
3. जलवायु और सर्वोत्तम मौसम
4. मिट्टी और pH
5. बुवाई / रोपाई और दूरी
6. सिंचाई
7. उर्वरक और जैविक विकल्प
8. प्रमुख कीट / रोग और नियंत्रण
9. कटाई का समय और उपज
10. भारत में बाजार भाव सीमा
11. पोषण और स्वास्थ्य लाभ
केवल हिंदी में स्पष्ट रूप से, बुलेट पॉइंट और इमोजी के साथ उत्तर दें।""",
}


def _format_entry(entry):
    return (
        f"{entry['emoji']} **{entry['name']} — Complete Guide**\n\n"
        f"**Category:** {entry['category']}\n"
        f"**Local Names:** {entry['local']}\n"
        f"**Overview:** {entry['overview']}\n\n"
        f"🌱 **Popular Varieties (India):** {entry['varieties']}\n"
        f"🌦️ **Climate & Best Season:** {entry['season']}\n"
        f"🌍 **Soil & Ideal pH:** {entry['soil']}\n"
        f"📏 **Planting & Spacing:** {entry['spacing']}\n"
        f"💧 **Irrigation / Watering:** {entry['irrigation']}\n\n"
        f"🧪 **Fertilizers & Organic Options:**\n{entry['fertilizers']}\n\n"
        f"⚠️ **Common Pests, Diseases & Solutions:**\n{entry['diseases']}\n\n"
        f"🧺 **Harvest & Expected Yield:** {entry['harvest']}\n"
        f"💰 **Approx. Market Price (India):** {entry['price']}\n"
        f"💚 **Health Benefits & Uses:** {entry['benefits']}"
    )


# ════════════════════════════════════════════════════════════════════════
# Expanded Built-in Crop / Fruit / Vegetable Database
# ════════════════════════════════════════════════════════════════════════
CROP_DATABASE = {
    # ── FRUITS ──
    'guava': {
        'emoji': '🍐', 'name': 'Guava', 'category': 'Fruit',
        'local': 'Hindi: Amrood (अमरूद) | Telugu: Jama (జామ)',
        'overview': 'Hardy, high-profit tropical/subtropical fruit tree rich in Vitamin C, easy to grow with low maintenance.',
        'varieties': 'Allahabad Safeda, Lucknow-49 (Sardar), Arka Mridula, Lalit (pink pulp), Taiwan Pink, VNR Bihi',
        'season': 'Tropical/subtropical (15–40°C). Three flowering seasons: Ambe (Feb–Mar), Mrig (Jun–Jul), Hasta (Oct–Nov). Mrig/winter crop gives best quality.',
        'soil': 'Well-drained sandy loam to clay loam, pH 5.5–7.5. Tolerates light salinity.',
        'spacing': '6×6 m (traditional) or 3×3 m / 6×3 m (high-density planting). Propagated by air layering or grafting.',
        'irrigation': 'Young plants: every 4–5 days in summer. Bearing trees: drip irrigation 15–25 L/day/tree in summer; withhold water 20–30 days before flowering (bahar treatment).',
        'fertilizers': '- FYM/Vermicompost: 25–40 kg/tree/year\n- Bearing tree (5+ yrs): 500 g N + 250 g P + 500 g K per tree/year in 2 split doses\n- Micronutrient spray: Zinc Sulphate 0.5% + Boron 0.2% before flowering',
        'diseases': '- **Guava Wilt:** Drench with Carbendazim / Trichoderma; avoid waterlogging\n- **Fruit Fly:** Use methyl eugenol pheromone traps & bag fruits\n- **Anthracnose:** Spray Copper Oxychloride (3 g/L) or Carbendazim',
        'harvest': 'Starts bearing in 2–3 years (grafted). Fruits mature 110–140 days after flowering. Yield: 15–25 tons/hectare (mature orchard).',
        'price': '₹30–100/kg (higher for Taiwan Pink / VNR Bihi)',
        'benefits': 'Very high in Vitamin C (4× orange), fiber, potassium, antioxidants. Supports immunity, digestion, and blood sugar control.',
    },
    'mango': {
        'emoji': '🥭', 'name': 'Mango', 'category': 'Fruit',
        'local': 'Hindi: Aam (आम) | Telugu: Mamidi (మామిడి)',
        'overview': 'India\'s national fruit and leading export fruit crop, thriving in warm climates with a distinct dry flowering season.',
        'varieties': 'Alphonso (Hapus), Banganapalli (Benishan), Dasheri, Langra, Kesar, Totapuri, Mallika, Neelam',
        'season': '24–30°C ideal. Flowers Jan–Feb; harvests Apr–Jul depending on region and variety.',
        'soil': 'Deep, well-drained alluvial or red loamy soil, pH 5.5–7.5.',
        'spacing': '10×10 m (traditional) or 5×5 m (high density, e.g. Amrapali). Grafted saplings planted Jun–Sep.',
        'irrigation': 'Avoid irrigation 2–3 months before flowering. Irrigate every 10–15 days from fruit set to maturity.',
        'fertilizers': '- Age-based: 100 g N + 50 g P + 100 g K per year of age (cap at 10 yrs)\n- FYM: 50 kg/mature tree/year\n- Foliar spray: Zinc Sulphate + Borax for fruit set & less drop',
        'diseases': '- **Powdery Mildew:** Wettable Sulphur (2 g/L) at flowering\n- **Anthracnose:** Copper Oxychloride or Carbendazim\n- **Mango Hopper:** Imidacloprid spray before flower opening',
        'harvest': 'Grafted trees bear from year 3–4. Yield: 8–15 tons/hectare (higher in high-density).',
        'price': '₹30–250/kg depending on variety and season',
        'benefits': 'Rich in Vitamins A, C, E, beta-carotene, and antioxidants. Supports vision, immunity, and energy.',
    },
    'banana': {
        'emoji': '🍌', 'name': 'Banana', 'category': 'Fruit',
        'local': 'Hindi: Kela (केला) | Telugu: Arati (అరటి)',
        'overview': 'Fast-growing, high-yielding year-round fruit crop ideal for tissue-culture commercial farming.',
        'varieties': 'Grand Naine (G9), Robusta, Dwarf Cavendish, Rasthali, Poovan, Nendran, Karpooravalli',
        'season': 'Warm humid climate (20–35°C). Plant year-round (Jun–Aug and Feb–Mar best in most of India).',
        'soil': 'Deep, rich, well-drained loamy soil, pH 6.0–7.5.',
        'spacing': '1.8×1.8 m (tissue culture G9, ~1,200 plants/acre).',
        'irrigation': 'High water need; drip irrigation (8–20 L/day/plant) gives best yield and saves 40% water.',
        'fertilizers': '- Per plant/cycle: 200 g N + 60 g P + 300 g K (fertigation splits best)\n- FYM/Vermicompost: 10–15 kg/pit at planting\n- Micronutrients: Zinc, Boron, Magnesium foliar spray',
        'diseases': '- **Panama Wilt:** Use tissue-culture plants + Trichoderma soil drench\n- **Sigatoka Leaf Spot:** Propiconazole or Mancozeb spray\n- **Bunchy Top Virus:** Control aphids & rogue infected plants',
        'harvest': '11–13 months after planting (G9). Yield: 25–40 tons/acre.',
        'price': '₹15–50/kg (₹15–45/dozen retail)',
        'benefits': 'Instant energy source; high in potassium, Vitamin B6, fiber, and magnesium.',
    },
    'apple': {
        'emoji': '🍎', 'name': 'Apple', 'category': 'Fruit',
        'local': 'Hindi: Seb (सेब) | Telugu: Apple (ఆపిల్)',
        'overview': 'Temperate fruit crop grown mainly in hilly Himalayan regions requiring winter chilling hours.',
        'varieties': 'Royal Delicious, Red Delicious, Golden Delicious, Gala, Granny Smith, Fuji, Anna (low-chill)',
        'season': 'Requires 1,000–1,600 chilling hours (<7°C). Harvested Jul–Oct.',
        'soil': 'Deep, fertile, well-drained loamy soil, pH 5.5–6.5.',
        'spacing': '6×6 m (standard) or 3×1 m (high-density dwarf rootstocks M9).',
        'irrigation': 'Regular moisture during fruit development (drip preferred); avoid waterlogging.',
        'fertilizers': '- Bearing tree: 700 g N + 350 g P + 700 g K/year + 40–50 kg FYM\n- Calcium Chloride foliar sprays prevent bitter pit',
        'diseases': '- **Apple Scab:** Captan / Mancozeb / Carbendazim schedule\n- **Powdery Mildew:** Sulphur / Hexaconazole\n- **Woolly Aphid:** Chlorpyrifos / biological control',
        'harvest': 'Bears in 3–5 years (high density). Yield: 10–25 tons/hectare.',
        'price': '₹60–220/kg depending on grade and variety',
        'benefits': 'High in soluble fiber (pectin), Vitamin C, and polyphenols; supports heart and gut health.',
    },
    'papaya': {
        'emoji': '🍈', 'name': 'Papaya', 'category': 'Fruit',
        'local': 'Hindi: Papeeta (पपीता) | Telugu: Boppayi (బొప్పాయి)',
        'overview': 'Fast-bearing tropical fruit returning income within 9–10 months of planting.',
        'varieties': 'Red Lady 786, Pusa Dwarf, Pusa Nanha, Co-7, Taiwan 786, Surya',
        'season': 'Warm frost-free climate (22–32°C). Best planting: Feb–Mar, Jun–Jul, Oct–Nov.',
        'soil': 'Well-drained fertile sandy loam, pH 6.0–7.0. Strictly avoid waterlogging.',
        'spacing': '1.8×1.8 m or 2×2 m (~1,000–1,200 plants/acre).',
        'irrigation': 'Light frequent drip irrigation; never let water stand near the stem.',
        'fertilizers': '- Per plant/year: 200 g N + 200 g P + 400 g K in 4–6 splits\n- Vermicompost: 5–10 kg/pit + Boron spray for fruit shape',
        'diseases': '- **Papaya Ring Spot Virus (PRSV):** Control aphids, use insect-net nurseries, grow border crops (maize)\n- **Collar/Root Rot:** Metalaxyl/Ridomil drench & raised beds\n- **Powdery Mildew:** Wettable Sulphur spray',
        'harvest': 'Starts harvesting 9–10 months after planting. Yield: 35–50 tons/hectare.',
        'price': '₹20–60/kg',
        'benefits': 'Rich in papain enzyme (digestion), Vitamins A & C, folate, and antioxidants.',
    },
    'pomegranate': {
        'emoji': '❤️', 'name': 'Pomegranate', 'category': 'Fruit',
        'local': 'Hindi: Anar (अनार) | Telugu: Danimma (దానిమ్మ)',
        'overview': 'Drought-tolerant, high-value arid/semi-arid fruit crop with strong domestic and export demand.',
        'varieties': 'Bhagwa, Ganesh, Mridula, Arakta, Ruby, Super Bhagwa',
        'season': 'Hot dry climate ideal (25–35°C). Three bahars: Mrig, Hasta (best), Ambe.',
        'soil': 'Medium loam to light soil with good drainage, pH 6.5–7.5.',
        'spacing': '4.5×3 m or 4×2.5 m (~300–400 plants/acre).',
        'irrigation': 'Drip irrigation 10–30 L/day/tree; avoid irregular watering to reduce fruit cracking.',
        'fertilizers': '- Bearing tree: 625 g N + 250 g P + 250 g K/year + 25 kg FYM\n- Boron + Calcium spray prevents fruit cracking',
        'diseases': '- **Bacterial Blight (Telya):** Strict pruning hygiene + Streptocycline + Copper Oxychloride\n- **Fruit Borer / Thrips:** Neem oil / Spinosad / bagging\n- **Wilt:** Propiconazole / Trichoderma drench',
        'harvest': '150–180 days after flowering. Yield: 8–15 tons/hectare.',
        'price': '₹60–180/kg',
        'benefits': 'Loaded with antioxidants, Vitamin C, potassium; supports heart health and hemoglobin.',
    },
    'grapes': {
        'emoji': '🍇', 'name': 'Grapes', 'category': 'Fruit',
        'local': 'Hindi: Angoor (अंगूर) | Telugu: Draksha (ద్రాక్ష)',
        'overview': 'High-income vine crop popular for fresh table consumption, raisins, and wine.',
        'varieties': 'Thompson Seedless, Sonaka, Sharad Seedless, Flame Seedless, Bangalore Blue, Manik Chaman',
        'season': 'Dry warm weather (15–35°C). Pruning in Apr (foundation) & Oct (fruit pruning).',
        'soil': 'Well-drained sandy loam to clay loam, pH 6.5–7.5.',
        'spacing': '3×1.5 m or 2.7×1.5 m on Y/bower trellis.',
        'irrigation': 'Drip irrigation essential; reduce water near ripening for higher sugar (TSS).',
        'fertilizers': '- High K demand: ~200–300 kg N, 120 kg P, 300 kg K/hectare/year via fertigation\n- Magnesium, Zinc, Boron foliar sprays',
        'diseases': '- **Downy Mildew:** Metalaxyl + Mancozeb\n- **Powdery Mildew:** Sulphur / Myclobutanil\n- **Anthracnose:** Carbendazim / Copper spray',
        'harvest': '110–140 days after fruit pruning. Yield: 20–30 tons/hectare.',
        'price': '₹40–140/kg',
        'benefits': 'Rich in resveratrol, Vitamins C & K, and natural hydration/antioxidants.',
    },
    'watermelon': {
        'emoji': '🍉', 'name': 'Watermelon', 'category': 'Fruit',
        'local': 'Hindi: Tarbooz (तरबूज) | Telugu: Puchakaya (పుచ్చకాయ)',
        'overview': 'Short-duration summer vine fruit delivering quick returns in 80–95 days.',
        'varieties': 'Sugar Baby, Arka Manik, Crimson Sweet, Black Beauty, Melody (seedless), Kiran',
        'season': 'Summer/Zaid (Feb–May) and Rabi in South India. Ideal temp: 24–32°C.',
        'soil': 'Sandy loam with good drainage, pH 6.0–7.0.',
        'spacing': '2–2.5 m between rows × 0.6–1 m between plants (raised beds + plastic mulch).',
        'irrigation': 'Drip every 2–3 days; reduce water 10 days before harvest for sweeter fruits.',
        'fertilizers': '- 80 kg N + 50 kg P + 50 kg K/hectare + 8–10 tons FYM\n- Calcium & Boron spray during flowering/fruit set',
        'diseases': '- **Powdery / Downy Mildew:** Sulphur / Mancozeb / Metalaxyl\n- **Fruit Fly:** Pheromone traps + bait spray\n- **Fusarium Wilt:** Crop rotation + Trichoderma',
        'harvest': '80–95 days after sowing (hollow thump sound & dried tendril). Yield: 25–40 tons/hectare.',
        'price': '₹10–35/kg',
        'benefits': '92% water (hydrating), rich in lycopene, Vitamins A & C, and citrulline.',
    },
    'orange': {
        'emoji': '🍊', 'name': 'Orange / Citrus (Sweet Lime)', 'category': 'Fruit',
        'local': 'Hindi: Santra (संतरा) | Telugu: Kamala / Bathayi (కమల / బత్తాయి)',
        'overview': 'Important citrus fruit crop suited to subtropical and tropical belts (Nagpur, Telangana, AP).',
        'varieties': 'Nagpur Mandarin, Kinnow, Coorg Mandarin, Sathgudi (Mosambi), Darjeeling Mandarin',
        'season': '15–32°C ideal. Main harvest: Nov–Feb (Mrig) & Mar–Apr (Ambe).',
        'soil': 'Deep well-drained loamy soil, pH 6.0–7.0; avoid heavy saline soil.',
        'spacing': '6×6 m (~110 trees/acre).',
        'irrigation': 'Drip irrigation 20–40 L/day for bearing trees; stress 3–4 weeks before bahar.',
        'fertilizers': '- Bearing tree: 600–800 g N + 300 g P + 400 g K/year + 30 kg FYM\n- Regular Zinc, Iron & Magnesium foliar sprays',
        'diseases': '- **Citrus Canker:** Streptocycline + Copper Oxychloride\n- **Gummosis / Root Rot:** Metalaxyl + Bordeaux paste on trunk\n- **Leaf Miner / Psylla:** Neem oil / Imidacloprid',
        'harvest': 'Bears from year 4–5. Yield: 15–25 tons/hectare.',
        'price': '₹30–100/kg',
        'benefits': 'Excellent Vitamin C, flavonoids, folate, and immunity support.',
    },
    'lemon': {
        'emoji': '🍋', 'name': 'Lemon / Acid Lime', 'category': 'Fruit',
        'local': 'Hindi: Nimbu (नींबू) | Telugu: Nimma (నిమ్మ)',
        'overview': 'Year-round demand citrus crop suitable for small and large orchards.',
        'varieties': 'Kagzi Lime, Sai Sharbati, Balaji, Vikram, Pramalini, Eureka Lemon',
        'season': 'Warm tropical/subtropical climate; yields in 3 flushes across the year.',
        'soil': 'Well-drained loamy soil, pH 6.5–7.5.',
        'spacing': '5×5 m or 6×6 m.',
        'irrigation': 'Drip irrigation recommended; avoid water stagnation around trunk.',
        'fertilizers': '- Bearing tree: 500 g N + 250 g P + 300 g K/year + 25 kg FYM\n- Zinc + Boron micronutrient spray twice a year',
        'diseases': '- **Citrus Canker:** Copper Oxychloride + Streptocycline\n- **Leaf Miner:** Imidacloprid / neem oil on new flushes\n- **Dieback:** Prune dead twigs + Bordeaux paste',
        'harvest': 'Starts bearing in 2.5–3 years. Yield: 10–15 tons/hectare.',
        'price': '₹40–180/kg (spikes in summer)',
        'benefits': 'High Vitamin C, citric acid, aids digestion, hydration, and immunity.',
    },
    'paprika': None,  # placeholder ignored below
    'coconut': {
        'emoji': '🥥', 'name': 'Coconut', 'category': 'Fruit / Plantation Crop',
        'local': 'Hindi: Nariyal (नारियल) | Telugu: Kobbari (కొబ్బరి)',
        'overview': 'Multi-purpose plantation palm ("Kalpavriksha") offering tender coconut, copra, oil, and coir.',
        'varieties': 'West Coast Tall (WCT), East Coast Tall (ECT), Chowghat Orange Dwarf, Gangabondam, DxT hybrids',
        'season': 'Coastal/tropical humid climate (20–32°C), rainfall 1,500–2,500 mm/year.',
        'soil': 'Coastal sandy, red loam, or alluvial soil, pH 5.5–8.0.',
        'spacing': '7.5×7.5 m (~70 palms/acre).',
        'irrigation': 'Drip irrigation 30–60 L/day/palm in dry months; mulching with coconut husks helps.',
        'fertilizers': '- Adult palm: 500 g N + 320 g P + 1,200 g K/year + 50 kg FYM/green manure\n- Borax 50 g/palm/year for nut set',
        'diseases': '- **Rhinoceros Beetle:** Hook out beetles + neem cake + Metarhizium\n- **Bud Rot:** Bordeaux paste / Copper Oxychloride in crown\n- **Eriophyid Mite:** Neem oil + Azadirachtin spray',
        'harvest': 'Tender nuts at 6–7 months; mature nuts at 11–12 months. Yield: 80–150 nuts/palm/year.',
        'price': '₹25–60/tender nut; ₹20–40/mature nut',
        'benefits': 'Natural electrolytes, healthy medium-chain fats (MCT), fiber, and versatile cooking/oil uses.',
    },
    'pineapple': {
        'emoji': '🍍', 'name': 'Pineapple', 'category': 'Fruit',
        'local': 'Hindi: Ananas (अनानास) | Telugu: Anasa (అనాస)',
        'overview': 'Tropical herbaceous perennial fruit suited to humid hills and coastal regions.',
        'varieties': 'Kew, Giant Kew, Queen, Mauritius, MD-2',
        'season': 'Warm humid climate (20–32°C). Planted Jun–Sep or Feb–Mar.',
        'soil': 'Acidic, well-drained sandy loam, pH 4.5–5.5.',
        'spacing': 'Double-row trenches: 90 cm × 60 cm × 30 cm.',
        'irrigation': 'Light frequent irrigation in dry months; avoid waterlogging.',
        'fertilizers': '- Per plant: 12 g N + 4 g P + 12 g K split over 3–4 applications\n- Ethrel spray induces uniform flowering',
        'diseases': '- **Heart/Root Rot:** Metalaxyl/Ridomil drench & good drainage\n- **Mealybug Wilt:** Quinalphos/Imidacloprid + ant control',
        'harvest': '15–18 months after planting. Yield: 40–60 tons/hectare.',
        'price': '₹30–70/kg',
        'benefits': 'Contains bromelain enzyme, Vitamin C, manganese; aids digestion and reduces inflammation.',
    },
    'strawberry': {
        'emoji': '🍓', 'name': 'Strawberry', 'category': 'Fruit',
        'local': 'Hindi: Strawberry (स्ट्रॉबेरी) | Telugu: Strawberry (స్ట్రాబెర్రీ)',
        'overview': 'High-value cool-season berry crop grown in Mahabaleshwar, Himachal, and increasingly in polyhouses.',
        'varieties': 'Winter Dawn, Camarosa, Sweet Charlie, Chandler, Sabrina, Nabila',
        'season': 'Cool climate (15–25°C). Plant Sep–Oct; harvest Nov–Mar.',
        'soil': 'Well-drained sandy loam rich in organic matter, pH 5.5–6.5.',
        'spacing': '30×30 cm on raised beds with black plastic mulch.',
        'irrigation': 'Drip irrigation daily/alternate days; avoid wetting fruit.',
        'fertilizers': '- Fertigation with balanced NPK 19:19:19, later high K (0:0:50) + Calcium Nitrate\n- Vermicompost 4–5 tons/acre basal',
        'diseases': '- **Gray Mold (Botrytis):** Captan / Carbendazim + ventilation\n- **Powdery Mildew:** Sulphur / Hexaconazole\n- **Spider Mites:** Abamectin / neem oil',
        'harvest': '60–75 days after planting. Yield: 8–15 tons/hectare (open) or higher in polyhouse.',
        'price': '₹150–450/kg',
        'benefits': 'Rich in Vitamin C, manganese, folate, and anthocyanins with very low calories.',
    },
    'sapota': {
        'emoji': '🟤', 'name': 'Sapota (Chikoo)', 'category': 'Fruit',
        'local': 'Hindi: Chikoo (चीकू) | Telugu: Sapota (సపోటా)',
        'overview': 'Hardy evergreen tropical fruit tree with steady yields and minimal pest issues.',
        'varieties': 'Kalipatti, Cricket Ball, Pala, DHS-1, Kirthibharthi',
        'season': 'Warm tropical (15–38°C). Two main harvests: Jan–Feb and May–Jun.',
        'soil': 'Deep alluvial, sandy loam or red soil, pH 6.0–8.0.',
        'spacing': '8×8 m or 10×10 m.',
        'irrigation': 'Drip irrigation every 7–10 days in summer; tolerates mild drought.',
        'fertilizers': '- Adult tree: 1 kg N + 0.5 kg P + 0.5 kg K/year + 40–50 kg FYM',
        'diseases': '- **Leaf Spot:** Mancozeb / Copper Oxychloride\n- **Chikoo Moth / Bud Borer:** Neem oil / Emamectin benzoate',
        'harvest': 'Bears from year 4–5 (grafted). Yield: 15–25 tons/hectare.',
        'price': '₹30–80/kg',
        'benefits': 'High natural energy, dietary fiber, iron, calcium, and Vitamins A & C.',
    },
    'dragon_fruit': {
        'emoji': '🐉', 'name': 'Dragon Fruit (Pitaya)', 'category': 'Fruit',
        'local': 'Hindi: Kamalam (कमलम) | Telugu: Dragon Fruit (డ్రాగన్ ఫ్రూట్)',
        'overview': 'Fast-growing cactus superfruit with strong Indian market prices and low water needs.',
        'varieties': 'Red Flesh (C-Red / Siam Red), White Flesh, Yellow Dragon',
        'season': 'Tropical/subtropical (20–35°C). Fruits appear May–Nov in multiple waves.',
        'soil': 'Well-drained sandy loam rich in organic matter, pH 5.5–7.0.',
        'spacing': '3×2.5 m with 5–6 ft concrete/RCC pole (4 cuttings per pole).',
        'irrigation': 'Low water crop; drip 2–4 L/pole twice weekly in summer.',
        'fertilizers': '- Organic-heavy: 10–15 kg FYM/vermicompost per pole/year + bone meal/rock phosphate\n- Balanced NPK + Calcium/Boron during fruiting',
        'diseases': '- **Stem Rot / Fungal Spots:** Copper Oxychloride + avoid overwatering\n- **Ants / Mealybugs:** Neem oil',
        'harvest': 'First harvest in 12–14 months; peaks in year 3. Yield: 8–12 tons/acre.',
        'price': '₹100–300/kg',
        'benefits': 'Rich in antioxidants (betalains), iron, magnesium, fiber, and low sugar.',
    },

    # ── VEGETABLES ──
    'tomato': {
        'emoji': '🍅', 'name': 'Tomato', 'category': 'Vegetable',
        'local': 'Hindi: Tamatar (टमाटर) | Telugu: Tomato (టమాటో)',
        'overview': 'India\'s most widely grown commercial vegetable crop with fast returns and multiple seasonal cycles.',
        'varieties': 'Pusa Ruby, Arka Rakshak (disease-resistant), Arka Vikas, Himsona, Abhinav, US-440',
        'season': 'Year-round (best Oct–Feb). Ideal temp: 20–27°C.',
        'soil': 'Well-drained sandy loam/loamy soil, pH 6.0–7.0.',
        'spacing': '60×45 cm or 90×45 cm on raised beds with staking.',
        'irrigation': 'Drip every 2–3 days; avoid overhead watering and sudden swings (causes fruit cracking).',
        'fertilizers': '- Basal: 10 tons FYM/acre + DAP/NPK\n- Fertigation: NPK 19:19:19 → 13:0:45 + Calcium Nitrate\n- Boron spray at flowering',
        'diseases': '- **Early/Late Blight:** Mancozeb / Azoxystrobin\n- **Leaf Curl Virus:** Control whitefly (yellow sticky traps + Imidacloprid)\n- **Fruit Borer:** Spinosad / Emamectin benzoate',
        'harvest': 'First picking 60–75 days after transplanting. Yield: 25–45 tons/hectare (higher for hybrids).',
        'price': '₹15–80/kg (volatile seasonally)',
        'benefits': 'Rich in lycopene, Vitamin C, potassium, and antioxidants for heart & skin health.',
    },
    'potato': {
        'emoji': '🥔', 'name': 'Potato', 'category': 'Vegetable',
        'local': 'Hindi: Aloo (आलू) | Telugu: Bangaladumpa (బంగాళదుంప)',
        'overview': 'Staple cool-season tuber crop grown extensively in UP, West Bengal, Bihar, and Gujarat.',
        'varieties': 'Kufri Jyoti, Kufri Pukhraj, Kufri Chipsona-1, Kufri Bahar, Kufri Sindhuri',
        'season': 'Rabi (Oct–Feb) in plains; summer in hills. Ideal temp: 15–22°C for tuberization.',
        'soil': 'Loose, fertile, well-drained sandy loam, pH 5.5–6.5.',
        'spacing': '60×20 cm ridges & furrows (earthing up at 30 days).',
        'irrigation': 'Light irrigation at 7–10 day intervals; stop 10–15 days before harvest for firm skin.',
        'fertilizers': '- Per acre: 75 kg N + 35 kg P + 50 kg K + 8–10 tons FYM\n- Seed tuber treatment with Trichoderma/Mancozeb',
        'diseases': '- **Late Blight:** Metalaxyl + Mancozeb preventive spray\n- **Early Blight:** Chlorothalonil / Mancozeb\n- **Aphids:** Imidacloprid / neem oil',
        'harvest': '80–110 days after planting. Yield: 20–30 tons/hectare.',
        'price': '₹12–40/kg',
        'benefits': 'Good energy (complex carbs), potassium, Vitamin C, and Vitamin B6.',
    },
    'onion': {
        'emoji': '🧅', 'name': 'Onion', 'category': 'Vegetable',
        'local': 'Hindi: Pyaz (प्याज) | Telugu: Ullipaya (ఉల్లిపాయ)',
        'overview': 'Essential kitchen bulb crop cultivated across Kharif, late Kharif, and Rabi seasons.',
        'varieties': 'Nasik Red (N-53), Bhima Super, Bhima Kiran, Agrifound Light Red, Pusa Red, Arka Kalyan',
        'season': 'Rabi (Nov–Dec transplant) gives best storage quality; Kharif (Jun–Jul).',
        'soil': 'Well-drained loamy/alluvial soil, pH 6.0–7.0.',
        'spacing': '15×10 cm on flat or raised beds.',
        'irrigation': 'Every 7–10 days (drip/sprinkler ideal); stop 15 days before harvest.',
        'fertilizers': '- Per acre: 40–50 kg N + 25 kg P + 25 kg K + Sulphur 15 kg\n- FYM: 8–10 tons/acre',
        'diseases': '- **Purple Blotch:** Mancozeb / Tebuconazole\n- **Thrips:** Fipronil / Spinosad + blue sticky traps\n- **Neck Rot:** Proper curing/drying after harvest',
        'harvest': '110–130 days after transplanting (when 50% necks fall). Yield: 15–25 tons/hectare.',
        'price': '₹15–60/kg',
        'benefits': 'Contains quercetin antioxidant, prebiotic fiber, Vitamins C & B6.',
    },
    'brinjal': {
        'emoji': '🍆', 'name': 'Brinjal (Eggplant)', 'category': 'Vegetable',
        'local': 'Hindi: Baingan (बैंगन) | Telugu: Vankaya (వంకాయ)',
        'overview': 'Prolific warm-season vegetable bearing continuously for several months.',
        'varieties': 'Pusa Purple Long, Pusa Purple Round, Arka Navneet, Arka Kusumakar, Bharta hybrids',
        'season': 'Year-round in South India; Kharif & Rabi in North. Ideal temp: 22–30°C.',
        'soil': 'Fertile, well-drained sandy loam to clay loam, pH 5.5–6.8.',
        'spacing': '75×60 cm or 60×60 cm.',
        'irrigation': 'Every 3–4 days in summer, 7–10 days in winter (drip best).',
        'fertilizers': '- Per acre: 40 kg N + 25 kg P + 25 kg K + 8–10 tons FYM\n- Top-dress Urea at 30 & 60 days',
        'diseases': '- **Shoot & Fruit Borer:** Pheromone traps + Spinosad / Emamectin + prune wilted shoots\n- **Little Leaf Virus:** Control leafhoppers & rogue infected plants\n- **Bacterial Wilt:** Resistant varieties + Trichoderma',
        'harvest': 'First harvest 55–70 days after transplanting. Yield: 25–40 tons/hectare.',
        'price': '₹15–55/kg',
        'benefits': 'Low-calorie, high fiber, potassium, nasunin antioxidant (in purple skin).',
    },
    'okra': {
        'emoji': '🥒', 'name': 'Okra (Lady\'s Finger)', 'category': 'Vegetable',
        'local': 'Hindi: Bhindi (भिंडी) | Telugu: Bendakaya (బెండకాయ)',
        'overview': 'Fast-growing warm-weather vegetable with continuous daily/alternate-day harvesting.',
        'varieties': 'Pusa Sawani, Arka Anamika, Parbhani Kranti, Radhika, Syngenta OH-102',
        'season': 'Kharif (Jun–Jul) & Summer (Feb–Mar); year-round in mild frost-free zones.',
        'soil': 'Well-drained sandy loam, pH 6.0–6.8.',
        'spacing': '45×30 cm (Kharif) or 30×20 cm (summer).',
        'irrigation': 'Every 4–5 days in summer; good drainage during monsoon.',
        'fertilizers': '- Per acre: 35–40 kg N + 20 kg P + 20 kg K + 6–8 tons FYM',
        'diseases': '- **Yellow Vein Mosaic Virus (YVMV):** Use resistant varieties + control whitefly\n- **Fruit Borer:** Neem oil / Emamectin benzoate\n- **Powdery Mildew:** Wettable Sulphur spray',
        'harvest': 'Starts 45–50 days after sowing; pick tender pods every 2 days. Yield: 10–15 tons/hectare.',
        'price': '₹20–70/kg',
        'benefits': 'Rich in fiber, folate, Vitamin K, Vitamin C; supports blood sugar control & digestion.',
    },
    'chilli': {
        'emoji': '🌶️', 'name': 'Chilli (Green & Red)', 'category': 'Vegetable / Spice',
        'local': 'Hindi: Mirch (मिर्च) | Telugu: Mirchi (మిర్చి)',
        'overview': 'Major Indian cash crop & spice grown heavily in Andhra Pradesh, Telangana, Karnataka, and Maharashtra.',
        'varieties': 'Guntur Sannam (S4), Teja, Byadgi, Pusa Jwala, Arka Lohit, Kashmiri Chilli',
        'season': 'Kharif (Jun–Jul) & Rabi (Sep–Oct). Ideal temp: 20–30°C.',
        'soil': 'Well-drained black cotton or sandy loam, pH 6.0–7.0.',
        'spacing': '60×45 cm or 90×45 cm (drip + mulch).',
        'irrigation': 'Light frequent irrigation; avoid water stress at flowering and excess moisture in root zone.',
        'fertilizers': '- Per acre: 50 kg N + 25 kg P + 25 kg K + 8–10 tons FYM\n- Calcium, Boron & Zinc sprays boost flower set and color',
        'diseases': '- **Thrips & Mites (Leaf Curl):** Fipronil / Spinetoram / Abamectin + sticky traps\n- **Anthracnose / Dieback:** Azoxystrobin / Mancozeb\n- **Powdery Mildew:** Sulphur spray',
        'harvest': 'Green chilli: 60–75 days; Dry red chilli: 110–150 days. Yield: 15–20 t/ha (green) or 2–4 t/ha (dry).',
        'price': 'Green: ₹25–90/kg | Dry red: ₹120–280/kg',
        'benefits': 'High in Vitamin C, Vitamin A, and capsaicin (metabolism & antioxidant benefits).',
    },
    'cabbage': {
        'emoji': '🥬', 'name': 'Cabbage', 'category': 'Vegetable',
        'local': 'Hindi: Patta Gobhi (पत्ता गोभी) | Telugu: Cabbage (క్యాబేజీ)',
        'overview': 'High-yielding cool-season leafy head vegetable suited to winter farming.',
        'varieties': 'Golden Acre, Pride of India, Pusa Mukta, Green Express, Saint',
        'season': 'Rabi (Sep–Jan); ideal temp 15–22°C.',
        'soil': 'Fertile sandy loam to clay loam, pH 6.0–6.8.',
        'spacing': '45×45 cm.',
        'irrigation': 'Keep soil evenly moist (every 5–7 days); avoid sudden heavy watering at maturity.',
        'fertilizers': '- Per acre: 50 kg N + 25 kg P + 25 kg K + 8 tons FYM\n- Boron spray prevents hollow stem',
        'diseases': '- **Diamondback Moth (DBM):** Bt (Bacillus thuringiensis) / Spinosad / mustard trap crop\n- **Black Rot:** Seed treatment + Copper Oxychloride\n- **Aphids:** Neem oil / Imidacloprid',
        'harvest': '65–90 days after transplanting. Yield: 25–40 tons/hectare.',
        'price': '₹10–35/kg',
        'benefits': 'Rich in Vitamins K & C, fiber, and cancer-fighting glucosinolates.',
    },
    'cauliflower': {
        'emoji': '🥦', 'name': 'Cauliflower', 'category': 'Vegetable',
        'local': 'Hindi: Phool Gobhi (फूल गोभी) | Telugu: Cauliflower (కాలీఫ్లవర్)',
        'overview': 'Popular cool-season cole crop valued for its tender white curd.',
        'varieties': 'Pusa Snowball K-1, Pusa Katki, Early Kunwari, Madhuri, Syngenta Snow Mystique',
        'season': 'Early (Aug–Sep), Mid (Sep–Oct), Late (Oct–Dec). Ideal temp: 15–20°C.',
        'soil': 'Fertile, well-drained loamy soil, pH 6.0–7.0.',
        'spacing': '45×45 cm (early) or 60×45 cm (late).',
        'irrigation': 'Every 5–7 days; critical at curd initiation.',
        'fertilizers': '- Per acre: 50 kg N + 25 kg P + 25 kg K + 8–10 tons FYM\n- Boron + Molybdenum prevent browning & whiptail',
        'diseases': '- **Diamondback Moth:** Bt / Spinosad\n- **Downy Mildew:** Metalaxyl + Mancozeb\n- **Black Rot:** Copper spray + resistant seed',
        'harvest': '65–100 days after transplanting. Yield: 20–30 tons/hectare.',
        'price': '₹15–50/kg (or ₹15–45/piece)',
        'benefits': 'Low-carb, high in Vitamin C, Vitamin K, choline, and fiber.',
    },
    'carrot': {
        'emoji': '🥕', 'name': 'Carrot', 'category': 'Vegetable',
        'local': 'Hindi: Gajar (गाजर) | Telugu: Carrot (క్యారెట్)',
        'overview': 'Cool-season root vegetable prized for beta-carotene and steady market demand.',
        'varieties': 'Pusa Rudhira, Pusa Kesar, Nantes, Ooty-1, Early Nantes, Kuroda',
        'season': 'Rabi (Sep–Nov sowing in plains); year-round in hills. Ideal temp: 15–20°C.',
        'soil': 'Deep, loose, stone-free sandy loam, pH 6.0–6.8.',
        'spacing': '30×7–10 cm on raised ridges.',
        'irrigation': 'Light uniform watering; irregular watering causes root splitting.',
        'fertilizers': '- Per acre: 30 kg N + 20 kg P + 30 kg K + well-decomposed FYM (avoid fresh manure)',
        'diseases': '- **Alternaria Leaf Blight:** Mancozeb spray\n- **Root Forking/Nematodes:** Loose soil + neem cake\n- **Powdery Mildew:** Wettable Sulphur',
        'harvest': '80–100 days after sowing. Yield: 20–30 tons/hectare.',
        'price': '₹20–60/kg',
        'benefits': 'Very rich in beta-carotene (Vitamin A), fiber, potassium; supports eye & skin health.',
    },
    'cucumber': {
        'emoji': '🥒', 'name': 'Cucumber', 'category': 'Vegetable',
        'local': 'Hindi: Kheera (खीरा) | Telugu: Dosakaya / Kheera (కీరా దోస)',
        'overview': 'Quick-turnaround vine vegetable ideal for open fields and polyhouse farming.',
        'varieties': 'Poinsett, Pusa Uday, Japanese Long Green, Malini, Multistar (polyhouse)',
        'season': 'Summer (Feb–Apr) and Kharif (Jun–Jul). Ideal temp: 20–30°C.',
        'soil': 'Sandy loam rich in organic matter, pH 6.0–7.0.',
        'spacing': '1.5×0.6 m (with trellis for clean straight fruits).',
        'irrigation': 'Frequent light drip irrigation; crucial during fruit sizing.',
        'fertilizers': '- Per acre: 35 kg N + 20 kg P + 25 kg K + 6–8 tons FYM',
        'diseases': '- **Downy / Powdery Mildew:** Mancozeb / Sulphur / Azoxystrobin\n- **Fruit Fly:** Pheromone traps + bait spray\n- **Red Pumpkin Beetle:** Neem oil / Spinosad',
        'harvest': '45–55 days after sowing. Yield: 15–25 tons/hectare (open), 50+ tons/ha (polyhouse).',
        'price': '₹15–50/kg',
        'benefits': '95% water, low calorie, hydrating, Vitamin K & antioxidants.',
    },
    'spinach': {
        'emoji': '🥬', 'name': 'Spinach (Palak)', 'category': 'Leafy Vegetable',
        'local': 'Hindi: Palak (पालक) | Telugu: Palakura (పాలకూర)',
        'overview': 'Ultra-fast leafy green ready for first cutting in just 30–35 days.',
        'varieties': 'All Green, Pusa Bharati, Pusa Jyoti, Jobner Green, Arka Anupama',
        'season': 'Best Sep–Feb (cool weather); grows year-round in mild climates.',
        'soil': 'Well-drained fertile loamy soil, pH 6.0–7.0.',
        'spacing': '20×5–10 cm (raised beds).',
        'irrigation': 'Light watering every 4–6 days to keep leaves tender.',
        'fertilizers': '- 6–8 tons FYM/acre + light Nitrogen boost (Urea) after each cutting',
        'diseases': '- **Leaf Spot:** Mancozeb (respect pre-harvest gap)\n- **Aphids / Leaf Miner:** Neem oil / soap spray',
        'harvest': '30–35 days after sowing; 3–4 cuttings every 15 days. Yield: 10–15 tons/hectare.',
        'price': '₹15–45/kg (or ₹10–25/bunch)',
        'benefits': 'Rich in iron, folate, calcium, Vitamins A, C & K.',
    },
    'garlic': {
        'emoji': '🧄', 'name': 'Garlic', 'category': 'Vegetable / Spice',
        'local': 'Hindi: Lahsun (लहसुन) | Telugu: Vellulli (వెల్లుల్లి)',
        'overview': 'High-value cool-season bulb spice crop with long storage life.',
        'varieties': 'Yamuna Safed (G-1, G-50, G-282), Bhima Omkar, Bhima Purple, Ooty-1',
        'season': 'Rabi (Oct–Nov planting); harvested Feb–Apr.',
        'soil': 'Fertile, well-drained sandy loam, pH 6.0–7.0.',
        'spacing': '15×10 cm (cloves planted 3–4 cm deep, pointed tip up).',
        'irrigation': 'Every 7–10 days; stop 15–20 days before harvest.',
        'fertilizers': '- Per acre: 40 kg N + 25 kg P + 25 kg K + 15 kg Sulphur + 8–10 tons FYM',
        'diseases': '- **Purple Blotch:** Mancozeb / Propiconazole\n- **Thrips:** Fipronil / Spinosad\n- **Basal Rot:** Carbendazim clove treatment',
        'harvest': '130–150 days after planting. Yield: 8–12 tons/hectare.',
        'price': '₹80–300/kg',
        'benefits': 'Contains allicin; supports heart health, immunity, and cholesterol balance.',
    },
    'ginger': {
        'emoji': '🫚', 'name': 'Ginger', 'category': 'Spice / Rhizome',
        'local': 'Hindi: Adrak (अदरक) | Telugu: Allam (అల్లం)',
        'overview': 'Profitable partial-shade rhizome spice crop well suited to intercropping.',
        'varieties': 'Varada, Mahima, Rejatha, Nadia, Rio-de-Janeiro, Maran',
        'season': 'Plant Apr–May (pre-monsoon); warm humid climate (20–30°C).',
        'soil': 'Well-drained loamy soil rich in humus, pH 5.5–6.5.',
        'spacing': '30×25 cm on raised beds with heavy leaf mulch.',
        'irrigation': 'Light irrigation until monsoon; drain excess water strictly.',
        'fertilizers': '- FYM/Compost: 10–12 tons/acre basal + neem cake 800 kg/acre\n- Split NPK: 30 kg N + 20 kg P + 20 kg K/acre',
        'diseases': '- **Rhizome Rot:** Treat seed rhizomes with Trichoderma / Metalaxyl + raised beds\n- **Shoot Borer:** Neem oil / Spinosad\n- **Leaf Spot:** Mancozeb',
        'harvest': 'Green ginger: 6 months; dry ginger: 8–9 months. Yield: 15–25 tons/hectare (fresh).',
        'price': '₹50–200/kg (fresh)',
        'benefits': 'Rich in gingerol; eases nausea, inflammation, cold, and improves digestion.',
    },
    'pumpkin': {
        'emoji': '🎃', 'name': 'Pumpkin', 'category': 'Vegetable',
        'local': 'Hindi: Kaddu (कद्दू) | Telugu: Gummadikaya (గుమ్మడికాయ)',
        'overview': 'Low-maintenance vine vegetable with long storage life.',
        'varieties': 'Arka Suryamukhi, Arka Chandan, Pusa Vishwas, Pusa Vikas, CM-14',
        'season': 'Kharif (Jun–Jul) & Summer (Jan–Mar). Ideal temp: 22–30°C.',
        'soil': 'Well-drained sandy loam, pH 6.0–7.0.',
        'spacing': '2.5–3 m × 1–1.5 m.',
        'irrigation': 'Every 5–7 days in summer; avoid wetting foliage late in day.',
        'fertilizers': '- 6–8 tons FYM/acre + 30 kg N + 20 kg P + 20 kg K/acre',
        'diseases': '- **Powdery Mildew:** Wettable Sulphur\n- **Fruit Fly:** Pheromone traps\n- **Mosaic Virus:** Control aphids/whitefly',
        'harvest': '90–120 days after sowing. Yield: 20–30 tons/hectare.',
        'price': '₹15–40/kg',
        'benefits': 'High in Vitamin A, beta-carotene, potassium, and fiber.',
    },
    'bottle_gourd': {
        'emoji': '🥒', 'name': 'Bottle Gourd (Lauki)', 'category': 'Vegetable',
        'local': 'Hindi: Lauki (लौकी) | Telugu: Sorakaya (సొరకాయ)',
        'overview': 'High-yielding climber vegetable with strong everyday household demand.',
        'varieties': 'Pusa Naveen, Pusa Summer Prolific Long, Arka Bahar, Samrat, Warad',
        'season': 'Summer (Feb–Mar) & Kharif (Jun–Jul).',
        'soil': 'Well-drained sandy loam, pH 6.0–7.0.',
        'spacing': '2–3 m × 1 m on pandal/trellis.',
        'irrigation': 'Every 4–5 days in summer.',
        'fertilizers': '- 8 tons FYM/acre + 35 kg N + 20 kg P + 20 kg K/acre',
        'diseases': '- **Downy/Powdery Mildew:** Mancozeb / Sulphur\n- **Fruit Fly:** Methyl eugenol / cue-lure traps',
        'harvest': '55–65 days after sowing. Yield: 25–35 tons/hectare.',
        'price': '₹15–45/kg',
        'benefits': '96% water, cooling, light on stomach, supports hydration & weight management.',
    },
    'bitter_gourd': {
        'emoji': '🥒', 'name': 'Bitter Gourd (Karela)', 'category': 'Vegetable',
        'local': 'Hindi: Karela (करेला) | Telugu: Kakarakaya (కాకరకాయ)',
        'overview': 'Medicinal & high-demand vine vegetable prized in Indian diets.',
        'varieties': 'Pusa Do Mausami, Arka Harit, Priya, Co-1, Abhishek',
        'season': 'Summer (Jan–Mar) & Kharif (Jun–Jul).',
        'soil': 'Well-drained sandy loam, pH 6.0–7.0.',
        'spacing': '2×1 m on trellis/bowers.',
        'irrigation': 'Light irrigation every 4–5 days in dry weather.',
        'fertilizers': '- 8 tons FYM/acre + 30 kg N + 20 kg P + 20 kg K/acre',
        'diseases': '- **Fruit Fly:** Cue-lure pheromone traps\n- **Powdery Mildew:** Wettable Sulphur',
        'harvest': '55–65 days after sowing. Yield: 10–18 tons/hectare.',
        'price': '₹25–75/kg',
        'benefits': 'Known for supporting blood sugar balance; rich in Vitamin C, iron, and antioxidants.',
    },
    'peas': {
        'emoji': '🫛', 'name': 'Green Peas', 'category': 'Vegetable / Legume',
        'local': 'Hindi: Matar (मटर) | Telugu: Batani (బఠాణీ)',
        'overview': 'Cool-season nitrogen-fixing legume crop great for rotation.',
        'varieties': 'Arkel, Azad P-1, Bonneville, Pusa Pragati, AP-3',
        'season': 'Rabi (Oct–Nov sowing); ideal temp 13–20°C.',
        'soil': 'Well-drained loamy soil, pH 6.0–7.5.',
        'spacing': '30×10 cm.',
        'irrigation': 'Critical at flowering and pod filling (3–4 irrigations total).',
        'fertilizers': '- Rhizobium seed inoculation + 15 kg N + 25 kg P + 20 kg K/acre',
        'diseases': '- **Powdery Mildew:** Wettable Sulphur / Karathane\n- **Pod Borer:** Emamectin benzoate / neem oil',
        'harvest': '60–80 days after sowing. Yield: 8–12 tons/hectare (green pods).',
        'price': '₹30–120/kg',
        'benefits': 'High plant protein, fiber, folate, Vitamins A, C & K.',
    },

    # ── FIELD CROPS / GRAINS / CASH CROPS ──
    'rice': {
        'emoji': '🌾', 'name': 'Rice (Paddy)', 'category': 'Cereal / Grain Crop',
        'local': 'Hindi: Chawal / Dhan (धान) | Telugu: Vari / Biyyam (వరి)',
        'overview': 'India\'s primary staple food crop, mostly grown in Kharif season with flooded fields or SRI method.',
        'varieties': 'BPT 5204 (Samba Mahsuri), MTU 1010, Pusa Basmati 1121, IR-64, Swarna, RNR 15048',
        'season': 'Kharif (Jun–Nov) & Rabi (Nov–Apr). Warm humid climate (20–37°C).',
        'soil': 'Clay loam / alluvial soil with good water retention, pH 5.5–6.5.',
        'spacing': '20×15 cm (conventional) or 25×25 cm (SRI method).',
        'irrigation': '5–7 cm standing water (or Alternate Wetting & Drying to save 30% water).',
        'fertilizers': '- Per acre: Urea 110–130 kg + DAP 50–60 kg + MOP 25–30 kg (split N at basal, tillering, panicle)\n- Zinc Sulphate 10 kg/acre if deficient',
        'diseases': '- **Blast:** Tricyclazole\n- **Bacterial Leaf Blight (BLB):** Streptocycline + Copper\n- **Stem Borer / BPH:** Chlorantraniliprole / Pymetrozine',
        'harvest': '110–145 days depending on variety. Yield: 20–28 quintals/acre.',
        'price': 'MSP ~₹2,300/quintal; market ₹2,200–4,500/quintal (higher for Basmati)',
        'benefits': 'Primary energy source (carbohydrates), easy to digest, gluten-free.',
    },
    'wheat': {
        'emoji': '🌾', 'name': 'Wheat', 'category': 'Cereal / Grain Crop',
        'local': 'Hindi: Gehun (गेहूं) | Telugu: Godhuma (గోధుమ)',
        'overview': 'Major Rabi cereal crop of Northern and Central India.',
        'varieties': 'HD-2967, HD-3086, PBW-343, DBW-187, WH-1105, Sharbati',
        'season': 'Rabi (Oct–Mar). Cool growing season (15–25°C), dry warm harvest.',
        'soil': 'Fertile loamy / clay loam soil, pH 6.0–7.5.',
        'spacing': '20–22.5 cm row spacing.',
        'irrigation': '5–6 irrigations at critical stages (CRI at 21 days, tillering, flowering, milking, dough).',
        'fertilizers': '- Per acre: Urea 110–130 kg + DAP 50 kg + MOP 25 kg',
        'diseases': '- **Yellow/Brown Rust:** Propiconazole\n- **Karnal Bunt / Smut:** Seed treatment with Carboxin/Thiram\n- **Aphids:** Imidacloprid if threshold crossed',
        'harvest': '120–140 days after sowing. Yield: 18–24 quintals/acre.',
        'price': 'MSP ~₹2,275–2,425/quintal',
        'benefits': 'Good source of complex carbs, fiber, protein, B vitamins, and iron.',
    },
    'cotton': {
        'emoji': '☁️', 'name': 'Cotton', 'category': 'Fiber / Cash Crop',
        'local': 'Hindi: Kapas (कपास) | Telugu: Patti (పత్తి)',
        'overview': 'Major fiber cash crop ("White Gold") widely grown in Telangana, Gujarat, Maharashtra, and AP.',
        'varieties': 'Bt Cotton hybrids (RCH-659, Mallika, Bollgard II hybrids)',
        'season': 'Kharif (May–Jul sowing; harvest Oct–Jan). Ideal temp: 21–30°C.',
        'soil': 'Black cotton (regur) soil or deep loam, pH 6.0–8.0.',
        'spacing': '90×60 cm or 120×60 cm (HDPS: 90×15 cm).',
        'irrigation': 'Moderate; critical at square formation, flowering, and boll development (drip boosts yield).',
        'fertilizers': '- Per acre: 50–60 kg N + 25 kg P + 25 kg K + 5 tons FYM\n- Magnesium & Boron sprays reduce reddening & boll drop',
        'diseases': '- **Pink Bollworm:** Pheromone traps + mating disruption + Spinetoram/Emamectin\n- **Whitefly / Sucking Pests:** Neem oil / Flonicamid\n- **Wilt / Leaf Spot:** Trichoderma / Mancozeb',
        'harvest': '150–180 days (multiple pickings). Yield: 8–14 quintals/acre.',
        'price': 'MSP ~₹7,100–7,500/quintal (medium/long staple)',
        'benefits': 'Primary natural textile fiber plus cottonseed oil and protein meal.',
    },
    'maize': {
        'emoji': '🌽', 'name': 'Maize (Corn)', 'category': 'Cereal / Grain Crop',
        'local': 'Hindi: Makka (मक्का) | Telugu: Mokkajonna (మొక్కజొన్న)',
        'overview': 'Versatile food, feed, and industrial crop grown across all three seasons.',
        'varieties': 'DHM-117, NK-6240, Pioneer P3396, Sweet Corn (Sugar-75), HQPM-1',
        'season': 'Kharif (Jun–Jul), Rabi (Oct–Nov), Spring (Feb). Temp: 21–30°C.',
        'soil': 'Well-drained sandy loam to silt loam, pH 5.5–7.5.',
        'spacing': '60×20 cm or 75×20 cm.',
        'irrigation': 'Critical at knee-high, tasseling, silking, and grain filling.',
        'fertilizers': '- Per acre: 50–60 kg N + 25 kg P + 20 kg K + 5 tons FYM + Zinc Sulphate 10 kg',
        'diseases': '- **Fall Armyworm (FAW):** Emamectin benzoate / Spinetoram / neem oil in whorl\n- **Turcicum Leaf Blight:** Mancozeb spray',
        'harvest': '90–115 days (sweet corn: 70–80 days). Yield: 25–35 quintals/acre.',
        'price': 'MSP ~₹2,225/quintal',
        'benefits': 'Good source of carbohydrates, fiber, lutein, and B vitamins.',
    },
    'sugarcane': {
        'emoji': '🎋', 'name': 'Sugarcane', 'category': 'Cash Crop',
        'local': 'Hindi: Ganna (गन्ना) | Telugu: Cheruku (చెరకు)',
        'overview': 'Long-duration tropical cash crop producing sugar, jaggery, and ethanol.',
        'varieties': 'Co-0238, Co-86032, Co-0118, CoM-0265, Co-94012',
        'season': 'Suru (Jan–Feb), Adsali (Jul–Aug), Autumn (Sep–Oct).',
        'soil': 'Deep, fertile clay loam/alluvial soil, pH 6.5–7.5.',
        'spacing': '90–120 cm (paired row trench for drip).',
        'irrigation': 'High water requirement (1,500–2,000 mm); subsurface drip saves 40–50% water.',
        'fertilizers': '- Per acre: 100–120 kg N + 35 kg P + 40 kg K + 10 tons FYM/pressmud',
        'diseases': '- **Red Rot:** Use disease-free setts + Carbendazim dip + crop rotation\n- **Early Shoot Borer:** Trichogramma egg cards / Chlorantraniliprole',
        'harvest': '10–12 months (14–16 for Adsali). Yield: 40–60 tons/acre.',
        'price': 'FRP ~₹340/quintal (varies by state SAP & sugar recovery)',
        'benefits': 'Primary source of sugar, natural jaggery, and renewable bio-ethanol.',
    },
    'groundnut': {
        'emoji': '🥜', 'name': 'Groundnut (Peanut)', 'category': 'Oilseed / Legume',
        'local': 'Hindi: Moongfali (मूंगफली) | Telugu: Verusenaga (వేరుశెనగ)',
        'overview': 'Important oilseed and protein legume adapted to red sandy loam soils.',
        'varieties': 'Kadiri-6 (K-6), K-9, TMV-2, TG-37A, JL-24, GJG-9',
        'season': 'Kharif (Jun–Jul) & Rabi (Oct–Nov). Ideal temp: 25–30°C.',
        'soil': 'Light, well-drained sandy loam, pH 6.0–6.8.',
        'spacing': '30×10 cm.',
        'irrigation': 'Critical at flowering, pegging, and pod development.',
        'fertilizers': '- Per acre: 10–12 kg N + 20 kg P + 20 kg K + Gypsum 200 kg/acre at flowering',
        'diseases': '- **Tikka Leaf Spot:** Carbendazim + Mancozeb\n- **Collar Rot:** Seed treatment with Thiram/Trichoderma\n- **White Grub:** Soil application of Metarhizium / Phorate',
        'harvest': '100–120 days after sowing. Yield: 8–14 quintals/acre.',
        'price': 'MSP ~₹6,783/quintal',
        'benefits': 'Rich in protein, healthy fats, Vitamin E, niacin, and magnesium.',
    },
    'turmeric': {
        'emoji': '🟡', 'name': 'Turmeric', 'category': 'Spice / Rhizome',
        'local': 'Hindi: Haldi (हल्दी) | Telugu: Pasupu (పసుపు)',
        'overview': 'High-demand medicinal spice crop grown widely in Telangana, Andhra Pradesh, Tamil Nadu, and Maharashtra.',
        'varieties': 'Salem, Erode, Duggirala, Nizamabad, Roma, Lakadong (high curcumin), Prathibha',
        'season': 'Plant May–Jun; warm humid climate (20–30°C).',
        'soil': 'Well-drained loamy / clay loam soil, pH 5.5–7.0.',
        'spacing': '45×20 cm on raised beds or ridges.',
        'irrigation': 'Every 7–10 days during dry weather (drip best).',
        'fertilizers': '- Per acre: 10–12 tons FYM + neem cake + 45 kg N + 25 kg P + 45 kg K',
        'diseases': '- **Rhizome Rot:** Trichoderma / Metalaxyl drench\n- **Leaf Blotch / Spot:** Mancozeb / Propiconazole',
        'harvest': '7–9 months (when leaves yellow & dry). Yield: 8–12 tons/acre (fresh) / 2–2.5 t (cured dry).',
        'price': 'Dry cured: ₹100–200/kg (higher for Lakadong)',
        'benefits': 'Rich in curcumin — powerful anti-inflammatory and antioxidant spice.',
    },
}

# Remove placeholder if present
CROP_DATABASE = {k: v for k, v in CROP_DATABASE.items() if v}

# Common aliases & frequent typos (including "goa" -> "guava"!)
CROP_ALIASES = {
    'guava': ['guava', 'goa', 'guva', 'gova', 'guavas', 'amrood', 'amrud', 'jama', 'jamakaya', 'జామ', 'अमरूद', 'peru'],
    'mango': ['mango', 'mangoes', 'mangos', 'aam', 'mamidi', 'మామిడి', 'आम'],
    'banana': ['banana', 'bananas', 'kela', 'arati', 'aratikaya', 'అరటి', 'केला', 'plantain'],
    'apple': ['apple', 'apples', 'seb', 'ఆపిల్', 'सेब'],
    'papaya': ['papaya', 'papeeta', 'papita', 'boppayi', 'బొప్పాయి', 'पपीता'],
    'pomegranate': ['pomegranate', 'anar', 'danimma', 'దానిమ్మ', 'अनार'],
    'grapes': ['grape', 'grapes', 'angoor', 'angur', 'draksha', 'ద్రాక్ష', 'अंगूर'],
    'watermelon': ['watermelon', 'tarbooz', 'tarbuj', 'puchakaya', 'పుచ్చకాయ', 'तरबूज'],
    'orange': ['orange', 'oranges', 'santra', 'mosambi', 'bathayi', 'kamala', 'citrus', 'కమల', 'बత్తాయి', 'संतरा'],
    'lemon': ['lemon', 'lemons', 'lime', 'nimbu', 'nimma', 'nimmakaya', 'నిమ్మ', 'नींबू'],
    'coconut': ['coconut', 'nariyal', 'kobbari', 'కొబ్బరి', 'नारियल'],
    'pineapple': ['pineapple', 'ananas', 'anasa', 'అనాస', 'अनानास'],
    'strawberry': ['strawberry', 'strawberries', 'స్ట్రాబెర్రీ', 'स्ट्रॉबेरी'],
    'sapota': ['sapota', 'chikoo', 'chiku', 'సపోటా', 'चीकू'],
    'dragon_fruit': ['dragon fruit', 'dragonfruit', 'pitaya', 'kamalam', 'డ్రాగన్'],
    'tomato': ['tomato', 'tomatoes', 'tamato', 'tamatar', 'టమాటో', 'టమాట', 'टमाटर'],
    'potato': ['potato', 'potatoes', 'aloo', 'alu', 'bangaladumpa', 'బంగాళదుంప', 'आलू'],
    'onion': ['onion', 'onions', 'pyaz', 'ullipaya', 'ఉల్లిపాయ', 'प्याज'],
    'brinjal': ['brinjal', 'brinjol', 'eggplant', 'baingan', 'vankaya', 'వంకాయ', 'बैंगन'],
    'okra': ['okra', 'bhindi', 'bhendi', 'ladyfinger', "lady's finger", 'ladysfinger', 'bendakaya', 'బెండకాయ', 'भिंडी'],
    'chilli': ['chilli', 'chili', 'chilly', 'chillies', 'mirch', 'mirchi', 'pepper', 'మిర్చి', 'मिर्च'],
    'cabbage': ['cabbage', 'patta gobhi', 'band gobhi', 'క్యాబేజీ', 'पत्ता गोभी'],
    'cauliflower': ['cauliflower', 'phool gobhi', 'gobhi', 'కాలీఫ్లవర్', 'फूल गोभी'],
    'carrot': ['carrot', 'carrots', 'gajar', 'క్యారెట్', 'गाजर'],
    'cucumber': ['cucumber', 'kheera', 'khira', 'dosakaya', 'కీరా', 'खीरा'],
    'spinach': ['spinach', 'palak', 'palakura', 'పాలకూర', 'पालक'],
    'garlic': ['garlic', 'lahsun', 'vellulli', 'వెల్లుల్లి', 'लहसुन'],
    'ginger': ['ginger', 'adrak', 'allam', 'అల్లం', 'अदरक'],
    'pumpkin': ['pumpkin', 'kaddu', 'gummadikaya', 'గుమ్మడికాయ', 'कद्दू'],
    'bottle_gourd': ['bottle gourd', 'bottlegourd', 'lauki', 'dudhi', 'sorakaya', 'సొరకాయ', 'लौकी'],
    'bitter_gourd': ['bitter gourd', 'bittergourd', 'karela', 'kakarakaya', 'కాకరకాయ', 'करेला'],
    'peas': ['peas', 'pea', 'matar', 'batani', 'బఠాణీ', 'मटर'],
    'rice': ['rice', 'paddy', 'dhan', 'chawal', 'biyyam', 'vari', 'బియ్యం', 'వరి', 'चावल', 'धान'],
    'wheat': ['wheat', 'gehu', 'gehun', 'గోధుమ', 'गेहूं'],
    'cotton': ['cotton', 'kapas', 'patti', 'పత్తి', 'कपास'],
    'maize': ['maize', 'corn', 'makka', 'mokkajonna', 'మొక్కజొన్న', 'मक्का'],
    'sugarcane': ['sugarcane', 'sugar cane', 'ganna', 'cheruku', 'చెరకు', 'गन्ना'],
    'groundnut': ['groundnut', 'peanut', 'peanuts', 'moongfali', 'verusenaga', 'వేరుశెనగ', 'मूंगफली'],
    'turmeric': ['turmeric', 'haldi', 'pasupu', 'పసుపు', 'हल्दी'],
}

# Build reverse lookup for fuzzy matching
_ALIAS_TO_CROP = {}
for _crop_key, _aliases in CROP_ALIASES.items():
    for _alias in _aliases:
        _ALIAS_TO_CROP[_alias.lower()] = _crop_key

# Existing non-crop general knowledge topics
FARMING_KB = {
    'en': {
        'hello': '🌿 **Hello! I am AgriBot!**\n\nAsk me about **any fruit, vegetable, crop, or spice** (e.g. guava, banana, tomato, turmeric, dragon fruit) and I\'ll share the full farming guide!\n\nI also help with:\n🧪 Fertilizers & soil\n💊 Plant diseases\n💧 Irrigation\n📅 Seasonal advice\n💰 Market prices',
        'fertilizer': '🧪 **Fertilizer Guide for Indian Farming**\n\n**Major Fertilizers:**\n- **Urea (46% N):** ₹266/bag - Best for leafy growth\n- **DAP (18-46-0):** ₹1,350/bag - For root & flower\n- **MOP (0-0-60):** ₹1,700/bag - For fruit quality\n- **NPK 20:20:20:** Balanced growth\n\n**Organic Options:**\n- 🐄 Vermicompost: 2-3 tons/acre\n- 🌿 Neem cake: Pest repellent + nutrition\n- 🦴 Bone meal: Phosphorus rich\n\n📅 **Application:**\n- Basal dose at sowing\n- Top dressing at 30 & 60 days\n- Never apply urea during rain',
        'soil': '🌍 **Soil Health Guide**\n\n**Testing:** Get soil tested at your nearest KVK (₹50-100)\n\n**Soil Types in India:**\n- **Alluvial:** Best for wheat, rice, sugarcane\n- **Black (Regur):** Cotton, soybean, groundnut\n- **Red:** Millets, groundnut, potato\n- **Laterite:** Tea, coffee, cashew\n\n🧪 **Improving Soil:**\n- Add organic matter yearly\n- Green manuring with Dhaincha\n- Crop rotation\n- Lime for acidic soil\n- Gypsum for alkaline soil',
        'irrigation': '💧 **Irrigation Guide**\n\n**Methods:**\n1. **Drip:** 90% efficiency, best for fruits & vegetables\n   - Govt subsidy: 55-90%\n2. **Sprinkler:** Good for wheat, pulses\n   - Govt subsidy: 50-80%\n3. **Flood:** Traditional, 40% efficiency\n\n**Water Requirements:**\n- Rice: 1200-1400mm\n- Wheat: 400-500mm\n- Cotton: 700-900mm\n- Sugarcane: 1500-2000mm\n\n💡 **Tips:**\n- Irrigate early morning or evening\n- Mulching saves 30% water\n- Sensor-based irrigation saves 40%',
        'disease': '💊 **Common Plant Diseases & Solutions**\n\n**Fungal:**\n- Powdery Mildew: Sulphur/Karathane spray\n- Downy Mildew: Metalaxyl spray\n- Rust: Propiconazole spray\n- Blight: Mancozeb/Copper spray\n\n**Bacterial:**\n- Wilt: Trichoderma soil treatment\n- Soft Rot: Streptocycline spray\n\n**Viral:**\n- Leaf Curl: Control vectors (whitefly)\n- Mosaic: Remove infected plants\n\n🛡️ **Prevention:**\n- Seed treatment with Thiram\n- Crop rotation\n- Resistant varieties\n- Clean cultivation',
        'weather': '🌦️ **Weather-Based Farming Tips**\n\n**Monsoon (Jun-Sep):**\n- Plant kharif crops: Rice, Cotton, Maize\n- Prepare drainage channels\n- Watch for fungal diseases\n\n**Winter (Oct-Feb):**\n- Plant rabi crops: Wheat, Mustard, Gram\n- Protect from frost\n- Good for vegetables\n\n**Summer (Mar-May):**\n- Mulching is essential\n- Summer ploughing\n- Plant: Watermelon, Muskmelon, Cucumber\n\n💡 **App:** Check IMD weather at mausam.imd.gov.in',
        'price': '💰 **Current Market Price Ranges (2026)**\n\n**Cereals:**\n- Rice: ₹2,200-3,000/quintal\n- Wheat: ₹2,200-2,800/quintal\n- Maize: ₹1,800-2,200/quintal\n\n**Vegetables:**\n- Tomato: ₹15-60/kg\n- Onion: ₹20-50/kg\n- Potato: ₹15-35/kg\n\n**Fruits:**\n- Mango: ₹30-200/kg\n- Banana: ₹15-40/kg\n- Guava: ₹30-100/kg\n\n📱 **Check live prices:** enam.gov.in\n📞 **Kisan Call Center:** 1800-180-1551',
        'organic': '🌿 **Organic Farming Guide**\n\n**Key Inputs:**\n- Vermicompost: 5 tons/acre\n- Jeevamrutha: 200L/acre monthly\n- Panchagavya: Spray every 15 days\n- Neem oil: Pest control\n\n**Bio-pesticides:**\n- Trichoderma: Soil-borne diseases\n- Beauveria: Insect control\n- Pseudomonas: Bacterial diseases\n\n**Certification:**\n- PGS-India (free)\n- NPOP certification\n- 3-year conversion period\n\n💰 **Premium:** 20-30% higher prices for organic produce',
    },
    'te': {
        'hello': '🌿 **నమస్కారం! నేను AgriBot!**\n\nఏ పండు, కూరగాయ లేదా పంట పేరు అయినా అడగండి — పూర్తి వివరాలు ఇస్తాను!\n🌾 పంటలు, పండ్లు & కూరగాయలు\n🧪 ఎరువులు & నేల\n💊 మొక్క వ్యాధులు\n💧 నీటిపారుదల\n💰 మార్కెట్ ధరలు',
        'fertilizer': '🧪 **ఎరువుల గైడ్**\n\n- **యూరియా (46% N):** ₹266/బ్యాగ్ - ఆకు పెరుగుదలకు\n- **DAP (18-46-0):** ₹1,350/బ్యాగ్ - వేరు & పువ్వుకు\n- **MOP (0-0-60):** ₹1,700/బ్యాగ్ - పండ్ల నాణ్యతకు\n- **వర్మికంపోస్ట్:** 2-3 టన్నులు/ఎకరం\n- **వేప పిండి:** పురుగు నివారణ',
        'soil': '🌍 **నేల ఆరోగ్య గైడ్**\n\nసమీప KVK లో నేల పరీక్ష చేయించండి (₹50-100).\n- ఒండ్రు: గోధుమ, వరి, చెరకు\n- నల్ల: పత్తి, సోయాబీన్\n- ఎరుపు: చిరుధాన్యాలు, వేరుశెనగ',
        'disease': '💊 **సాధారణ మొక్క వ్యాధులు**\n\n- పొడి తెగులు: సల్ఫర్\n- తుప్పు: ప్రొపికొనాజోల్\n- బ్లైట్: మాంకోజెబ్\n- వాడు: ట్రైకోడెర్మా నేల చికిత్స',
        'irrigation': '💧 **నీటిపారుదల గైడ్**\n\n1. **డ్రిప్:** 90% సామర్థ్యం (55-90% సబ్సిడీ)\n2. **స్ప్రింక్లర్:** గోధుమ, పప్పులకు\n3. **వరద:** 40% సామర్థ్యం',
        'price': '💰 **మార్కెట్ ధరలు (2026)**\n\n- బియ్యం: ₹2,200-3,000/క్వింటాల్\n- టమాటో: ₹15-60/కేజీ\n- ఉల్లిపాయ: ₹20-50/కేజీ\n- జామ: ₹30-100/కేజీ\n\n📱 enam.gov.in | 📞 1800-180-1551',
        'weather': '🌦️ **వాతావరణ చిట్కాలు**\n\n- ఖరీఫ్: వరి, పత్తి, మొక్కజొన్న\n- రబీ: గోధుమ, ఆవాలు\n- వేసవి: పుచ్చకాయ, దోసకాయ, మల్చింగ్',
        'organic': '🌿 **సేంద్రీయ వ్యవసాయం**\n\n- వర్మికంపోస్ట్: 5 టన్నులు/ఎకరం\n- జీవామృతం: 200L/ఎకరం నెలకు\n- పంచగవ్య, వేప నూనె',
    },
    'hi': {
        'hello': '🌿 **नमस्ते! मैं AgriBot हूं!**\n\nकिसी भी फल, सब्जी या फसल का नाम लिखें — मैं पूरी जानकारी दूंगा!\n🌾 फसलें, फल और सब्जियां\n🧪 उर्वरक और मिट्टी\n💊 रोग निदान\n💧 सिंचाई\n💰 बाजार भाव',
        'fertilizer': '🧪 **उर्वरक गाइड**\n\n- **यूरिया (46% N):** ₹266/बैग\n- **DAP (18-46-0):** ₹1,350/बैग\n- **MOP (0-0-60):** ₹1,700/बैग\n- **वर्मीकम्पोस्ट:** 2-3 टन/एकड़\n- **नीम खली:** कीट निवारक',
        'soil': '🌍 **मिट्टी स्वास्थ्य गाइड**\n\nनजदीकी KVK में मिट्टी परीक्षण करवाएं (₹50-100)।\n- जलोढ़: गेहूं, चावल, गन्ना\n- काली: कपास, सोयाबीन\n- लाल: बाजरा, मूंगफली',
        'disease': '💊 **पौधों की आम बीमारियां**\n\n- चूर्णिल आसिता: सल्फर\n- रस्ट: प्रोपिकोनाजोल\n- ब्लाइट: मैन्कोजेब\n- विल्ट: ट्राइकोडर्मा',
        'irrigation': '💧 **सिंचाई गाइड**\n\n1. **ड्रिप:** 90% दक्षता (55-90% सब्सिडी)\n2. **स्प्रिंकलर:** गेहूं, दालों के लिए\n3. **बाढ़:** 40% दक्षता',
        'price': '💰 **बाजार भाव (2026)**\n\n- चावल: ₹2,200-3,000/क्विंटल\n- टमाटर: ₹15-60/किग्रा\n- प्याज: ₹20-50/किग्रा\n- अमरूद: ₹30-100/किग्रा\n\n📱 enam.gov.in | 📞 1800-180-1551',
        'weather': '🌦️ **मौसम आधारित सलाह**\n\n- खरीफ: धान, कपास, मक्का\n- रबी: गेहूं, सरसों\n- गर्मी: तरबूज, ककड़ी, मल्चिंग',
        'organic': '🌿 **जैविक खेती**\n\n- वर्मीकम्पोस्ट: 5 टन/एकड़\n- जीवामृत: 200L/एकड़ मासिक\n- पंचगव्य, नीम तेल',
    },
}


def _match_crop(msg):
    """Match a user query against the built-in crop/fruit/vegetable database (exact, phrase, or fuzzy)."""
    cleaned = re.sub(r'[^a-z0-9\u0900-\u097f\u0c00-\u0c7f\s\']+', ' ', msg.lower()).strip()
    if not cleaned:
        return None

    # 1. Exact alias hit on whole input
    if cleaned in _ALIAS_TO_CROP:
        return _ALIAS_TO_CROP[cleaned]

    # 2. Substring phrase hit (longest alias first to avoid false hits)
    for alias in sorted(_ALIAS_TO_CROP.keys(), key=len, reverse=True):
        if len(alias) >= 3 and re.search(rf'(?:^|\s){re.escape(alias)}(?:$|\s)', cleaned):
            return _ALIAS_TO_CROP[alias]

    # 3. Strip common filler words and fuzzy match
    stop_words = {'how', 'to', 'grow', 'about', 'tell', 'me', 'give', 'details', 'info', 'information', 'for', 'the', 'a', 'an', 'of', 'in', 'india', 'farming', 'cultivation', 'guide', 'fruit', 'vegetable', 'crop', 'what', 'is', 'best', 'price', 'full', 'complete', 'all', 'want', 'please'}
    tokens = [t for t in cleaned.split() if t not in stop_words and len(t) >= 3]
    candidates = []
    if tokens:
        candidates.append(' '.join(tokens))
        candidates.extend(tokens)

    all_aliases = [a for a in _ALIAS_TO_CROP.keys() if a.isascii() and len(a) >= 4]
    for cand in candidates:
        if not cand.isascii():
            continue
        matches = difflib.get_close_matches(cand, all_aliases, n=1, cutoff=0.76)
        if matches:
            return _ALIAS_TO_CROP[matches[0]]
    return None


def _lookup_wikipedia_plant(query):
    """Free zero-key fallback for any other fruit/vegetable/crop not in the built-in DB."""
    stop_words = {'how', 'to', 'grow', 'about', 'tell', 'me', 'give', 'details', 'info', 'information', 'for', 'the', 'a', 'an', 'of', 'in', 'india', 'farming', 'cultivation', 'guide', 'what', 'is', 'full', 'complete', 'all', 'want', 'please'}
    cleaned = re.sub(r'[^a-zA-Z\s-]', ' ', query).strip()
    tokens = [t for t in cleaned.split() if t.lower() not in stop_words]
    if not tokens or len(tokens) > 4:
        return None
    term = ' '.join(tokens)
    if len(term) < 3:
        return None

    try:
        url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{urllib.parse.quote(term.replace(' ', '_'))}"
        resp = http_requests.get(url, headers={'User-Agent': 'SmartFarmAgriBot/1.0'}, timeout=6)
        if resp.status_code != 200:
            return None
        data = resp.json()
        if data.get('type') == 'disambiguation':
            return None
        extract = (data.get('extract') or '').strip()
        title = (data.get('title') or term.title()).strip()
        desc = (data.get('description') or '').lower()
        plant_terms = ('fruit', 'vegetable', 'plant', 'crop', 'species', 'herb', 'spice', 'grain', 'cereal', 'legume', 'pulse', 'nut', 'berry', 'tree', 'seed', 'root', 'tuber', 'flower', 'cultivar', 'genus', 'food', 'melon', 'gourd', 'bean', 'pea', 'squash', 'citrus', 'edible')
        combined = f"{desc} {extract[:300]}".lower()
        if not extract or not any(w in combined for w in plant_terms):
            return None
        page_url = data.get('content_urls', {}).get('desktop', {}).get('page', '')
        reply = (
            f"🌿 **{title} — Overview**\n\n"
            f"{extract}\n\n"
            f"💡 **General Growing Tips (Indian Conditions):**\n"
            f"- **Soil:** Well-drained loamy soil rich in organic compost/FYM\n"
            f"- **Irrigation:** Regular light watering; drip irrigation saves water and prevents root rot\n"
            f"- **Nutrition:** Basal vermicompost/FYM + balanced NPK matched to local soil test (KVK)\n"
            f"- **Pest Care:** Monitor leaves weekly; prefer neem oil traps and bio-control (Trichoderma)\n"
        )
        if page_url:
            reply += f"\n🔗 More info: {page_url}"
        return reply
    except Exception as e:
        print(f"[WARN] Wikipedia fallback error for '{term}': {e}")
        return None


def get_offline_response(message, lang='en'):
    """Get response from expanded crop/fruit/vegetable DB, general KB, or Wikipedia fallback."""
    msg = (message or '').lower().strip()
    kb = FARMING_KB.get(lang, FARMING_KB['en'])
    en_kb = FARMING_KB['en']

    # 1. Greeting check (exact short greetings only)
    if re.fullmatch(r'(hi+|hey+|hello+|namaste|start|help|నమస్కారం|नमस्ते)', msg):
        return kb.get('hello', en_kb['hello'])

    # 2. Match ANY crop / fruit / vegetable (including common typos like "goa" -> Guava)
    crop_key = _match_crop(msg)
    if crop_key and crop_key in CROP_DATABASE:
        entry = CROP_DATABASE[crop_key]
        header = ''
        if msg in ('goa', 'gova', 'guva'):
            header = '*(Showing guide for **Guava**)*\n\n'
        return header + _format_entry(entry)

    # 3. General farming topic keywords
    keywords = {
        'fertilizer': ['fertilizer', 'urea', 'dap', 'npk', 'manure', 'ఎరువు', 'उर्वरक', 'खाद'],
        'soil': ['soil', 'mitti', 'నేల', 'मिट्टी'],
        'irrigation': ['water', 'irrigation', 'drip', 'sprinkler', 'నీరు', 'पानी', 'सिंचाई'],
        'disease': ['disease', 'pest', 'blight', 'fungus', 'wilt', 'వ్యాధి', 'रोग', 'कीट'],
        'weather': ['weather', 'rain', 'monsoon', 'season', 'వాతావరణం', 'मौसम', 'बारिश'],
        'price': ['price', 'market', 'msp', 'sell', 'ధర', 'दाम', 'बाजार', 'मंडी'],
        'organic': ['organic', 'jaivik', 'natural', 'సేంద్రియ', 'जैविक'],
    }
    for topic, words in keywords.items():
        if any(w in msg for w in words):
            return kb.get(topic, en_kb[topic])

    # 4. Free Wikipedia lookup for any other fruit/vegetable/plant
    wiki_reply = _lookup_wikipedia_plant(message)
    if wiki_reply:
        return wiki_reply

    # 5. Friendly fallback listing what AgriBot supports
    defaults = {
        'en': '🌿 I can give **complete details** for any fruit, vegetable, crop, or spice!\n\n🍐 **Fruits:** guava, mango, banana, apple, papaya, pomegranate, grapes, watermelon, orange, lemon, coconut, pineapple, strawberry, sapota, dragon fruit\n🥕 **Vegetables:** tomato, potato, onion, brinjal, okra, chilli, cabbage, cauliflower, carrot, cucumber, spinach, garlic, ginger, pumpkin, bottle gourd, bitter gourd, peas\n🌾 **Crops:** rice, wheat, cotton, maize, sugarcane, groundnut, turmeric\n\nJust type any name (for example: *"guava"*, *"brinjal"*, or *"dragon fruit"*).',
        'te': '🌿 ఏ పండు, కూరగాయ లేదా పంట పేరు అయినా టైప్ చేయండి — పూర్తి వివరాలు ఇస్తాను!\n\n🍐 పండ్లు: జామ (guava), మామిడి, అరటి, బొప్పాయి, దానిమ్మ, ద్రాక్ష...\n🥕 కూరగాయలు: టమాటో, బంగాళదుంప, ఉల్లిపాయ, వంకాయ, బెండకాయ, మిర్చి...\n🌾 పంటలు: వరి, గోధుమ, పత్తి, మొక్కజొన్న, చెరకు, పసుపు...',
        'hi': '🌿 किसी भी फल, सब्जी या फसल का नाम लिखें — पूरी जानकारी मिलेगी!\n\n🍐 फल: अमरूद (guava), आम, केला, पपीता, अनार, अंगूर...\n🥕 सब्जियां: टमाटर, आलू, प्याज, बैंगन, भिंडी, मिर्च...\n🌾 फसलें: धान, गेहूं, कपास, मक्का, गन्ना, हल्दी...',
    }
    return defaults.get(lang, defaults['en'])


def call_gemini_http(payload):
    """Call Gemini REST API with model fallback."""
    api_key = _get_gemini_api_key()
    if not api_key or len(api_key) < 10:
        return None
    for model in GEMINI_MODELS:
        try:
            url = f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}'
            resp = http_requests.post(url, json=payload, timeout=30)
            resp_data = resp.json()
            if 'candidates' in resp_data:
                parts = resp_data['candidates'][0].get('content', {}).get('parts', [])
                text = parts[0].get('text', '') if parts else ''
                if text:
                    return str(text)
            elif resp.status_code == 429 or 'Quota exceeded' in str(resp_data):
                continue
            else:
                print(f"[WARN] Gemini API {model}: HTTP {resp.status_code} - {str(resp_data)[:200]}")
                if resp.status_code in (401, 403):
                    # Invalid/unauthorized key — skip remaining models immediately
                    return None
                continue
        except Exception as api_err:
            print(f"[WARN] Gemini HTTP error for {model}: {api_err}")
            continue
    return None


@agribot_router.post('/chat')
async def chat(request: Request):
    """Text chat with AgriBot"""
    try:
        data = await request.json()
        message = (data.get('message') or '').strip()
        lang = data.get('language', 'en')

        if not message:
            return JSONResponse(status_code=400, content={'error': 'Message is required'})

        system = SYSTEM_PROMPT.get(lang, SYSTEM_PROMPT['en'])
        lang_instruction = ''
        if lang == 'te':
            lang_instruction = 'IMPORTANT: Reply ONLY in Telugu (తెలుగు). '
        elif lang == 'hi':
            lang_instruction = 'IMPORTANT: Reply ONLY in Hindi (हिंदी). '

        full_prompt = f"{system}\n\n{lang_instruction}User question: {message}"

        api_payload = {
            'contents': [{'parts': [{'text': full_prompt}]}],
            'generationConfig': {'temperature': 0.6, 'maxOutputTokens': 2048}
        }
        reply = call_gemini_http(api_payload)

        # Smart fallback: expanded crop/fruit/veg DB + typo matching + Wikipedia
        if not reply:
            reply = get_offline_response(message, lang)

        if not isinstance(reply, str):
            reply = str(reply) if reply else get_offline_response('help', lang)

        print(f"AgriBot reply len={len(reply)} for '{message[:40]}'")
        return JSONResponse(content={'success': True, 'reply': reply})
    except Exception as e:
        print(f'AgriBot chat error: {e}')
        fallback = get_offline_response('help', 'en')
        return JSONResponse(content={'success': True, 'reply': fallback})


@agribot_router.post('/identify-plant')
async def identify_plant(request: Request, user_id: str = Depends(get_current_user)):
    """Identify plant from uploaded image"""
    try:
        form = await request.form()
        lang = form.get('language', 'en')

        if 'image' not in form:
            return JSONResponse(status_code=400, content={'error': 'Image is required'})

        image_file = form['image']
        image_bytes = await image_file.read()
        image_data = base64.b64encode(image_bytes).decode('utf-8')
        mime_type = image_file.content_type or 'image/jpeg'

        system = SYSTEM_PROMPT.get(lang, SYSTEM_PROMPT['en'])
        lang_instruction = ''
        if lang == 'te':
            lang_instruction = 'IMPORTANT: Reply ONLY in Telugu. '
        elif lang == 'hi':
            lang_instruction = 'IMPORTANT: Reply ONLY in Hindi. '

        prompt = f"""{system}

{lang_instruction}Identify this plant/crop/fruit/vegetable from the image. Provide:
1. Name (English, Hindi & Telugu if known) & Category
2. Varieties & Ideal Season
3. Soil & pH Requirements
4. Recommended Fertilizers & Organic Options
5. Watering & Care Instructions
6. Common Pests/Diseases & Solutions
7. Harvest Time, Yield & Market Price Range in India
8. Benefits & Advantages

Be detailed and practical for Indian farmers."""

        payload = {
            'contents': [{'parts': [
                {'text': prompt},
                {'inline_data': {'mime_type': mime_type, 'data': image_data}}
            ]}],
            'generationConfig': {'temperature': 0.4, 'maxOutputTokens': 2048}
        }
        reply = call_gemini_http(payload)

        if not reply:
            reply = 'Image Analysis\n\nI received your image, but the Gemini AI service is currently unavailable (check GEMINI_API_KEY).\n\nTry these alternatives:\n1. Type the fruit, vegetable, or crop name in text (e.g. "guava", "tomato", "banana")\n2. Describe the plant leaves, color, and size\n3. Try again once Gemini API is enabled'

        return {'success': True, 'reply': reply}
    except Exception as e:
        print(f'Plant identify error: {e}')
        return {'success': True, 'reply': 'Could not process the image right now. Please describe your plant or try again later.'}
