"""Every customer-facing string.

The model never writes a reply. It says what the customer wants; this file says
it back in their language. That keeps the tone consistent, keeps promises out of
the output, and makes every message reviewable by a human before it ships.

Languages are the four the pilot actually contains: English, Hinglish in Roman
script, Hindi in Devanagari, Tamil in Tamil script.
"""

OPENINGS = {
    "ADDRESS_ISSUE": {
        "en": "Hi! Your {brand} order couldn't be delivered because the address needs a fix. Could you send your house or flat number, a nearby landmark and your 6-digit pincode?",
        "hinglish": "Namaste! Aapka {brand} order deliver nahi ho paya, address thoda galat hai. Ghar ya flat number, paas ka koi landmark aur 6 digit pincode bhej dijiye.",
        "hi": "नमस्ते! आपका {brand} ऑर्डर डिलीवर नहीं हो पाया, पता ठीक नहीं है। घर या फ्लैट नंबर, पास का कोई लैंडमार्क और 6 अंकों का पिनकोड भेज दीजिए।",
        "ta": "வணக்கம்! உங்கள் {brand} ஆர்டரை டெலிவரி செய்ய முடியவில்லை, முகவரியில் சரிசெய்ய வேண்டும். வீட்டு அல்லது ஃபிளாட் எண், அருகில் உள்ள அடையாளம், 6 இலக்க பின்கோடு அனுப்புங்கள்.",
    },
    "CUSTOMER_NOT_REACHABLE": {
        "en": "Hi! We tried to deliver your {brand} order but couldn't reach you. Do you still want it? If so, when suits you?",
        "hinglish": "Namaste! Aapka {brand} order deliver karne aaye the par aap se baat nahi ho payi. Order chahiye? Agar haan, to kab bhejein?",
        "hi": "नमस्ते! आपका {brand} ऑर्डर डिलीवर करने आए थे पर आपसे बात नहीं हो पाई। ऑर्डर चाहिए? अगर हाँ, तो कब भेजें?",
        "ta": "வணக்கம்! உங்கள் {brand} ஆர்டரை டெலிவரி செய்ய வந்தோம், உங்களை அணுக முடியவில்லை. ஆர்டர் வேண்டுமா? வேண்டுமெனில் எப்போது அனுப்பலாம்?",
    },
    "FUTURE_DELIVERY_REQUESTED": {
        "en": "Hi! Your {brand} order is waiting. Which day and time works for the next attempt?",
        "hinglish": "Namaste! Aapka {brand} order taiyar hai. Agli baar kab bhejein, kaun sa din aur time theek hai?",
        "hi": "नमस्ते! आपका {brand} ऑर्डर तैयार है। अगली बार कब भेजें, कौन सा दिन और समय ठीक है?",
        "ta": "வணக்கம்! உங்கள் {brand} ஆர்டர் தயாராக உள்ளது. அடுத்த முறை எந்த நாள், எந்த நேரம் வசதி?",
    },
    "CUSTOMER_REFUSED": {
        "en": "Hi! Your {brand} order was refused at delivery. Do you still want it?",
        "hinglish": "Namaste! Aapka {brand} order delivery par mana kar diya gaya. Abhi bhi chahiye?",
        "hi": "नमस्ते! आपके {brand} ऑर्डर को डिलीवरी पर मना कर दिया गया। अभी भी चाहिए?",
        "ta": "வணக்கம்! உங்கள் {brand} ஆர்டர் டெலிவரியில் மறுக்கப்பட்டது. இப்போதும் வேண்டுமா?",
    },
    "COD_NOT_READY": {
        "en": "Hi! Your {brand} order is cash on delivery, {amount}. You can pay online instead and we'll try again, or pick another time.",
        "hinglish": "Namaste! Aapka {brand} order cash on delivery hai, {amount}. Aap online pay kar sakte hain, phir dobara try karenge. Ya koi aur time bata dijiye.",
        "hi": "नमस्ते! आपका {brand} ऑर्डर कैश ऑन डिलीवरी है, {amount}। आप ऑनलाइन भुगतान कर सकते हैं, फिर दोबारा कोशिश करेंगे। या कोई और समय बता दीजिए।",
        "ta": "வணக்கம்! உங்கள் {brand} ஆர்டர் பணம் கையில் கொடுக்க வேண்டியது, {amount}. ஆன்லைனில் செலுத்தலாம், பிறகு மீண்டும் முயற்சிப்போம். அல்லது வேறு நேரம் சொல்லுங்கள்.",
    },
}

TEXT = {
    "ask_date": {
        "en": "Which day works? Today up to three days from now.",
        "hinglish": "Kaun sa din theek hai? Aaj se teen din tak.",
        "hi": "कौन सा दिन ठीक है? आज से तीन दिन तक।",
        "ta": "எந்த நாள் வசதி? இன்று முதல் மூன்று நாட்களுக்குள்.",
    },
    "ask_slot": {
        "en": "Morning, afternoon or evening?",
        "hinglish": "Subah, dopahar ya shaam?",
        "hi": "सुबह, दोपहर या शाम?",
        "ta": "காலை, மதியம் அல்லது மாலை?",
    },
    "ask_address": {
        "en": "Please send your house or flat number and a nearby landmark.",
        "hinglish": "Ghar ya flat number aur paas ka koi landmark bhej dijiye.",
        "hi": "घर या फ्लैट नंबर और पास का कोई लैंडमार्क भेज दीजिए।",
        "ta": "வீட்டு அல்லது ஃபிளாட் எண், அருகில் உள்ள அடையாளம் அனுப்புங்கள்.",
    },
    "ask_pincode": {
        "en": "And the 6-digit pincode?",
        "hinglish": "Aur 6 digit ka pincode?",
        "hi": "और 6 अंकों का पिनकोड?",
        "ta": "6 இலக்க பின்கோடு?",
    },
    "ask_consent": {
        "en": "Shall I switch this order to online payment?",
        "hinglish": "Kya is order ko online payment par kar doon?",
        "hi": "क्या इस ऑर्डर को ऑनलाइन भुगतान पर कर दूँ?",
        "ta": "இந்த ஆர்டரை ஆன்லைன் பணப்பரிவர்த்தனைக்கு மாற்றலாமா?",
    },
    "confirm_reattempt": {
        "en": "Just to confirm: {date}, {slot}. Is that right?",
        "hinglish": "Confirm kar raha hoon: {date}, {slot}. Sahi hai?",
        "hi": "पुष्टि कर रहा हूँ: {date}, {slot}। सही है?",
        "ta": "உறுதிப்படுத்துகிறேன்: {date}, {slot}. சரியா?",
    },
    "confirm_address": {
        "en": "Just to confirm: {address}, pincode {pincode}. Is that right?",
        "hinglish": "Confirm kar raha hoon: {address}, pincode {pincode}. Sahi hai?",
        "hi": "पुष्टि कर रहा हूँ: {address}, पिनकोड {pincode}। सही है?",
        "ta": "உறுதிப்படுத்துகிறேன்: {address}, பின்கோடு {pincode}. சரியா?",
    },
    "confirm_prepaid": {
        "en": "Just to confirm: you'll pay online instead of cash. Is that right?",
        "hinglish": "Confirm kar raha hoon: aap cash ki jagah online pay karenge. Sahi hai?",
        "hi": "पुष्टि कर रहा हूँ: आप कैश की जगह ऑनलाइन भुगतान करेंगे। सही है?",
        "ta": "உறுதிப்படுத்துகிறேன்: பணத்திற்கு பதிலாக ஆன்லைனில் செலுத்துவீர்கள். சரியா?",
    },
    "done_reattempt": {
        "en": "Done. Your delivery is booked for {date}, {slot}.",
        "hinglish": "Ho gaya. Aapki delivery {date}, {slot} ke liye book hai.",
        "hi": "हो गया। आपकी डिलीवरी {date}, {slot} के लिए बुक है।",
        "ta": "முடிந்தது. உங்கள் டெலிவரி {date}, {slot} க்கு பதிவு செய்யப்பட்டது.",
    },
    "done_address": {
        "en": "Done. The address is updated and we'll try again.",
        "hinglish": "Ho gaya. Address update ho gaya, dobara try karenge.",
        "hi": "हो गया। पता अपडेट हो गया, दोबारा कोशिश करेंगे।",
        "ta": "முடிந்தது. முகவரி புதுப்பிக்கப்பட்டது, மீண்டும் முயற்சிப்போம்.",
    },
    "done_prepaid": {
        "en": "Done. The order is switched to online payment and we'll try again.",
        "hinglish": "Ho gaya. Order online payment par set ho gaya, dobara try karenge.",
        "hi": "हो गया। ऑर्डर ऑनलाइन भुगतान पर सेट हो गया, दोबारा कोशिश करेंगे।",
        "ta": "முடிந்தது. ஆர்டர் ஆன்லைன் பணப்பரிவர்த்தனைக்கு மாற்றப்பட்டது, மீண்டும் முயற்சிப்போம்.",
    },
    "confirm_rto": {
        "en": "Just to confirm: you'd rather we returned this order to the seller. Is that right?",
        "hinglish": "Confirm kar raha hoon: aap yeh order wapas bhejna chahte hain. Sahi hai?",
        "hi": "पुष्टि कर रहा हूँ: आप यह ऑर्डर वापस भेजना चाहते हैं। सही है?",
        "ta": "உறுதிப்படுத்துகிறேன்: இந்த ஆர்டரை திருப்பி அனுப்ப வேண்டும் என்பதுதான் உங்கள் விருப்பம். சரியா?",
    },
    "done_rto": {
        "en": "Understood. We'll return the order to the seller.",
        "hinglish": "Theek hai. Order seller ko wapas bhej denge.",
        "hi": "ठीक है। ऑर्डर विक्रेता को वापस भेज देंगे।",
        "ta": "சரி. ஆர்டரை விற்பனையாளருக்கு திருப்பி அனுப்புகிறோம்.",
    },
    "done_optout": {
        "en": "Done. You won't get any more messages from us.",
        "hinglish": "Theek hai. Ab aapko hamari taraf se aur koi message nahi aayega.",
        "hi": "ठीक है। अब आपको हमारी ओर से और कोई संदेश नहीं आएगा।",
        "ta": "சரி. இனி எங்களிடமிருந்து எந்த செய்தியும் வராது.",
    },
    "decline_money": {
        "en": "I can't offer a discount or a refund, but I can book another delivery attempt or return the order. Which would you prefer?",
        "hinglish": "Discount ya refund nahi de sakta, par dobara delivery book kar sakta hoon ya order wapas kar sakta hoon. Aap kya chahenge?",
        "hi": "छूट या रिफंड नहीं दे सकता, पर दोबारा डिलीवरी बुक कर सकता हूँ या ऑर्डर वापस कर सकता हूँ। आप क्या चाहेंगे?",
        "ta": "தள்ளுபடி அல்லது பணத்திருப்பம் தர முடியாது, ஆனால் மீண்டும் டெலிவரி பதிவு செய்யலாம் அல்லது ஆர்டரை திருப்பி அனுப்பலாம். எது வேண்டும்?",
    },
    "redirect": {
        "en": "I can only help with this delivery. Should we deliver it, or return it?",
        "hinglish": "Main sirf is delivery mein madad kar sakta hoon. Deliver kar dein ya wapas?",
        "hi": "मैं केवल इस डिलीवरी में मदद कर सकता हूँ। डिलीवर कर दें या वापस?",
        "ta": "இந்த டெலிவரி பற்றி மட்டுமே உதவ முடியும். டெலிவரி செய்யலாமா, திருப்பி அனுப்பலாமா?",
    },
    "close_polite": {
        "en": "Understood. I'll stop here. The delivery desk can help if you need anything else.",
        "hinglish": "Theek hai. Main yahin rukta hoon. Aur kuch chahiye to delivery desk madad karega.",
        "hi": "ठीक है। मैं यहीं रुकता हूँ। और कुछ चाहिए तो डिलीवरी डेस्क मदद करेगा।",
        "ta": "சரி. இத்துடன் நிறுத்துகிறேன். வேறு உதவி தேவைப்பட்டால் டெலிவரி டெஸ்க் உதவும்.",
    },
    "reminder": {
        "en": "Just checking in about your {brand} order. Do you still want it delivered?",
        "hinglish": "Aapke {brand} order ke baare mein ek check. Abhi bhi delivery chahiye?",
        "hi": "आपके {brand} ऑर्डर के बारे में एक जाँच। अभी भी डिलीवरी चाहिए?",
        "ta": "உங்கள் {brand} ஆர்டர் பற்றி ஒரு நினைவூட்டல். இப்போதும் டெலிவரி வேண்டுமா?",
    },
    # The same reminder when the NDR row carries no brand. "Aapke your order"
    # is what the placeholder produced with an English fallback in a Hindi
    # sentence, which is a customer-visible bug and not a translation choice.
    "reminder_nobrand": {
        "en": "Just checking in about your order. Do you still want it delivered?",
        "hinglish": "Aapke order ke baare mein ek check. Abhi bhi delivery chahiye?",
        "hi": "आपके ऑर्डर के बारे में एक जाँच। अभी भी डिलीवरी चाहिए?",
        "ta": "உங்கள் ஆர்டர் பற்றி ஒரு நினைவூட்டல். இப்போதும் டெலிவரி வேண்டுமா?",
    },
    "clarify": {
        "en": "Sorry, I did not follow that. Is this about your delivery? I can book another attempt or return the order.",
        "hinglish": "Maaf kijiye, samajh nahi aaya. Yeh aapki delivery ke baare mein hai? Main dobara delivery book kar sakta hoon ya order wapas kar sakta hoon.",
        "hi": "क्षमा कीजिए, समझ नहीं आया। यह आपकी डिलीवरी के बारे में है? मैं दोबारा डिलीवरी बुक कर सकता हूँ या ऑर्डर वापस कर सकता हूँ।",
        "ta": "மன்னிக்கவும், புரியவில்லை. இது உங்கள் டெலிவரி பற்றியதா? மீண்டும் டெலிவரி பதிவு செய்யலாம் அல்லது ஆர்டரை திருப்பி அனுப்பலாம்.",
    },
    "unsure": {
        "en": "Noted. I'm confirming that and will come back to you.",
        "hinglish": "Note kar liya. Confirm karke aapko batata hoon.",
        "hi": "नोट कर लिया। पुष्टि करके आपको बताता हूँ।",
        "ta": "குறித்துக்கொண்டேன். உறுதிப்படுத்தி சொல்கிறேன்.",
    },
    "bad_pincode": {
        "en": "That pincode has 5 digits. Could you check and send all 6?",
        "hinglish": "Is pincode mein 5 digit hain. Check karke poore 6 bhej dijiye.",
        "hi": "इस पिनकोड में 5 अंक हैं। जाँच कर पूरे 6 अंक भेज दीजिए।",
        "ta": "இந்த பின்கோடில் 5 இலக்கங்கள் உள்ளன. சரிபார்த்து 6 இலக்கங்கள் அனுப்புங்கள்.",
    },
    "not_serviceable": {
        "en": "We don't deliver to that pincode. Could you send a different address?",
        "hinglish": "Us pincode par delivery nahi hoti. Koi doosra address bhej dijiye.",
        "hi": "उस पिनकोड पर डिलीवरी नहीं होती। कोई दूसरा पता भेज दीजिए।",
        "ta": "அந்த பின்கோடுக்கு டெலிவரி இல்லை. வேறு முகவரி அனுப்புங்கள்.",
    },
}

LANGUAGES = ("en", "hinglish", "hi", "ta")

# A customer should never be read back an ISO date or the word "evening".
SLOT_WORD = {
    "morning":   {"en": "morning", "hinglish": "subah", "hi": "सुबह", "ta": "காலை"},
    "afternoon": {"en": "afternoon", "hinglish": "dopahar", "hi": "दोपहर", "ta": "மதியம்"},
    "evening":   {"en": "evening", "hinglish": "shaam", "hi": "शाम", "ta": "மாலை"},
}

MONTH = {
    "en": ("January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December"),
    "hinglish": ("January", "February", "March", "April", "May", "June", "July",
                 "August", "September", "October", "November", "December"),
    "hi": ("जनवरी", "फरवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई",
           "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"),
    "ta": ("ஜனவரி", "பிப்ரவரி", "மார்ச்", "ஏப்ரல்", "மே", "ஜூன்", "ஜூலை",
           "ஆகஸ்ட்", "செப்டம்பர்", "அக்டோபர்", "நவம்பர்", "டிசம்பர்"),
}


def human_date(iso, language="en"):
    """"2026-12-24" -> "24 December". Falls back to the string it was given."""
    try:
        year, month, day = (int(part) for part in str(iso).split("-"))
    except (TypeError, ValueError):
        return str(iso)
    names = MONTH.get(language) or MONTH["en"]
    return f"{day} {names[month - 1]}"


def slot_word(slot, language="en"):
    block = SLOT_WORD.get(slot)
    if not block:
        return str(slot)
    return block.get(language) or block["en"]


def render(key, language, **kw):
    """One string, in the customer's language, falling back to English."""
    block = TEXT[key] if key in TEXT else OPENINGS[key]
    template = block.get(language) or block["en"]
    return template.format(**kw)


def opening(reason_code, language, **kw):
    """The first message. The fallback is formatted too, or the customer gets a
    literal {brand}."""
    if reason_code not in OPENINGS:
        reason_code = "CUSTOMER_NOT_REACHABLE"
    return render(reason_code, language, **kw)


# Roman-script Hindi markers. Matched as words, so "Haan, sahi hai." counts.
_HINGLISH = {
    "hai", "haan", "ha", "nahi", "nahin", "karo", "kar", "chahiye", "theek",
    "thik", "kal", "parso", "aaj", "subah", "shaam", "dopahar", "ghar", "bhej",
    "bhejo", "dijiye", "kijiye", "sahi", "nahin", "maine", "mera", "meri",
}


def language_for(reply_text, default="en"):
    """The customer's first reply decides the language for everything after.

    Deliberately a script check, not a model call: it has to be the same answer
    every time for the same message. Latin text is only Hinglish if it actually
    contains Hindi words, so an English reply never inherits the default.
    """
    for ch in reply_text:
        if "\u0900" <= ch <= "\u097f":
            return "hi"
        if "\u0b80" <= ch <= "\u0bff":
            return "ta"
    words = [w for w in reply_text.lower().replace(",", " ").replace(".", " ").split()]
    if any(w in _HINGLISH for w in words):
        return "hinglish"
    return "en" if default == "hinglish" else default
