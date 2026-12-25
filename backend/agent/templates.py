"""Multilingual customer-facing message templates (en, hi, ta, hinglish)."""

from __future__ import annotations

import re
from typing import Any

from backend.time_utils import format_date_human, valid_reattempt_dates

T: dict[str, dict[str, Any]] = {
    "opener_unreachable": {
        "en": lambda p: f"Hi {p['name']}, this is Dellivery. We tried delivering your {p['brand']} order ({p['item']}) today but couldn't reach you. When should we try again? Pick a day (today to {p['lastDate']}) and a slot: morning, afternoon or evening.",
        "hi": lambda p: f"नमस्ते {p['name']}, डेलिवरी की ओर से संपर्क। आपका {p['brand']} ऑर्डर ({p['item']}) आज डिलीवर नहीं हो सका — हम आपसे संपर्क नहीं कर पाए। हम कब दोबारा आएँ? आज से {p['lastDate']} तक, सुबह, दोपहर या शाम में से चुनें।",
        "ta": lambda p: f"வணக்கம் {p['name']}, Dellivery இலிருந்து. உங்கள் {p['brand']} ஆர்டர் ({p['item']}) இன்று டெலிவர் செய்ய முடியவில்லை — உங்களைத் தொடர்பு கொள்ள முடியவில்லை. எப்போது மீண்டும் வரட்டும்? இன்று முதல் {p['lastDate']} வரை, காலை / மதியம் / மாலை தேர்வு செய்யவும்.",
        "hinglish": lambda p: f"Hi {p['name']}, Dellivery se baat ho rahi hai. Aapka {p['brand']} order ({p['item']}) aaj deliver nahi ho saka — hum aapse contact nahi kar paye. Kab dobara aayein? Aaj se {p['lastDate']} tak, subah, dopahar ya shaam.",
    },
    "opener_address": {
        "en": lambda p: f"Hi {p['name']}, this is Dellivery. Our courier couldn't find your address for the {p['brand']} order ({p['item']}). Please share the complete address: house/flat number, street, landmark and 6-digit pincode.",
        "hi": lambda p: f"नमस्ते {p['name']}, डेलिवरी की ओर से संपर्क। आपके {p['brand']} ऑर्डर ({p['item']}) के लिए हमारे कूरियर को आपका पता नहीं मिला। कृपया पूरा पता भेजें: मकान/फ्लैट नंबर, गली, लैंडमार्क और 6 अंकों का पिनकोड।",
        "ta": lambda p: f"வணக்கம் {p['name']}, Dellivery இலிருந்து. உங்கள் {p['brand']} ஆர்டருக்கு ({p['item']}) உங்கள் முகவரியை எங்கள் டெலிவரி பணியாளரால் கண்டுபிடிக்க முடியவில்லை. முழு முகவரியை அனுப்பவும்: வீடு / ஃப்ளேட் எண், தெரு, அடையாளம், 6 இலக்க பின்கோடு.",
        "hinglish": lambda p: f"Hi {p['name']}, Dellivery se baat ho rahi hai. Aapke {p['brand']} order ({p['item']}) ke liye humare courier ko aapka address nahi mila. Poora address bhejein: ghar/flat number, galli, landmark aur 6 digit ka pincode.",
    },
    "opener_refused": {
        "en": lambda p: f"Hi {p['name']}, this is Dellivery. Our courier noted that you refused delivery of your {p['brand']} order ({p['item']}). If something is wrong, tell me — I can reschedule, correct the address, or arrange a return.",
        "hi": lambda p: f"नमस्ते {p['name']}, डेलिवरी की ओर से संपर्क। हमारे कूरियर ने बताया कि आपने {p['brand']} ऑर्डर ({p['item']}) लेने से मना कर दिया। अगर कोई दिक्कत है तो बताइए — हम दोबारा डिलीवरी, पता ठीक करने या वापसी की व्यवस्था कर सकते हैं।",
        "ta": lambda p: f"வணக்கம் {p['name']}, Dellivery இலிருந்து. உங்கள் {p['brand']} ஆர்டரை ({p['item']}) நீங்கள் நிராகரித்ததாக எங்கள் டெலிவரி பணியாளர் தெரிவித்துள்ளார். ஏதாவது பிரச்சனை இருந்தால் சொல்லுங்கள் — மீண்டும் டெலிவரி, முகவரி திருத்தம் அல்லது திருப்பி அனுப்புதல் செய்யலாம்.",
        "hinglish": lambda p: f"Hi {p['name']}, Dellivery se baat ho rahi hai. Hamare courier ne bataya ki aapne {p['brand']} order ({p['item']}) lene se mana kar diya. Agar koi dikkat hai to bataiye — hum dobara delivery, address theek karna ya return ka intezam kar sakte hain.",
    },
    "opener_cod": {
        "en": lambda p: f"Hi {p['name']}, this is Dellivery. Cash wasn't ready when our courier visited for your {p['brand']} order ({p['item']}). You can pay online now and we'll re-attempt, or pick a new delivery slot.",
        "hi": lambda p: f"नमस्ते {p['name']}, डेलिवरी की ओर से संपर्क। आपके {p['brand']} ऑर्डर ({p['item']}) के समय नकद तैयार नहीं था। आप अभी ऑनलाइन भुगतान कर सकते हैं या नया डिलीवरी स्लॉट चुन सकते हैं।",
        "ta": lambda p: f"வணக்கம் {p['name']}, Dellivery இலிருந்து. உங்கள் {p['brand']} ஆர்டருக்கு ({p['item']}) பணம் தயாராக இல்லாததால் டெலிவரி நிறுத்தப்பட்டது. இப்போது ஆன்லைனில் பணம் செலுத்தலாம் அல்லது புதிய நேரத்தைத் தேர்வு செய்யலாம்.",
        "hinglish": lambda p: f"Hi {p['name']}, Dellivery se baat ho rahi hai. Aapke {p['brand']} order ({p['item']}) ke time cash tayyar nahi tha. Aap abhi online payment kar sakte hain ya naya delivery slot chun sakte hain.",
    },
    "opener_future": {
        "en": lambda p: f"Hi {p['name']}, this is Dellivery. You asked us to deliver your {p['brand']} order ({p['item']}) later. When should we come? Pick a day (today to {p['lastDate']}) and a slot: morning, afternoon or evening.",
        "hi": lambda p: f"नमस्ते {p['name']}, डेलिवरी की ओर से संपर्क। आपने हमें {p['brand']} ऑर्डर ({p['item']}) बाद में डिलीवर करने के लिए कहा था। हम कब आएँ? आज से {p['lastDate']} तक, सुबह, दोपहर या शाम में से चुनें।",
        "ta": lambda p: f"வணக்கம் {p['name']}, Dellivery இலிருந்து. உங்கள் {p['brand']} ஆர்டரை ({p['item']}) பின்னர் டெலிவர் செய்யும்படி நீங்கள் கேட்டுள்ளீர்கள். எப்போது வரட்டும்? இன்று முதல் {p['lastDate']} வரை, காலை / மதியம் / மாலை தேர்வு செய்யவும்.",
        "hinglish": lambda p: f"Hi {p['name']}, Dellivery se baat ho rahi hai. Aapne humein {p['brand']} order ({p['item']}) baad mein deliver karne ke liye kaha tha. Kab aayein? Aaj se {p['lastDate']} tak, subah, dopahar ya shaam.",
    },
    "ask_slot": {
        "en": lambda _: "Sure. Which day and slot work for you? We can deliver today or in the next 3 days (no Sundays), in the morning, afternoon or evening.",
        "hi": lambda _: "ठीक है। कौन सा दिन और समय आपको सुविधाजनक है? हम आज या अगले 3 दिनों में (रविवार को नहीं) सुबह, दोपहर या शाम आ सकते हैं।",
        "ta": lambda _: "சரி. எந்த நாள் மற்றும் நேரம் உங்களுக்கு வசதியாக இருக்கும்? இன்று அல்லது அடுத்த 3 நாட்களில் (ஞாயிற்றுக்கிழமை தவிர) காலை, மதியம் அல்லது மாலை வரலாம்.",
        "hinglish": lambda _: "Theek hai. Kaun sa din aur time aapko suit karega? Hum aaj ya agle 3 din mein (Sunday ko nahi) subah, dopahar ya shaam aa sakte hain.",
    },
    "ask_address": {
        "en": lambda _: "Please share the complete address: house/flat number, street, landmark and 6-digit pincode.",
        "hi": lambda _: "कृपया पूरा पता भेजें: मकान/फ्लैट नंबर, गली, लैंडमार्क और 6 अंकों का पिनकोड।",
        "ta": lambda _: "முழு முகவரியை அனுப்பவும்: வீடு / ஃப்ளேட் எண், தெரு, அடையாளம், 6 இலக்க பின்கோடு.",
        "hinglish": lambda _: "Poora address bhejein: ghar/flat number, galli, landmark aur 6 digit ka pincode.",
    },
    "bad_pincode": {
        "en": lambda _: "That pincode isn't serviceable. Please check and send the correct 6-digit pincode.",
        "hi": lambda _: "यह पिनकोड सर्विसेबल नहीं है। कृपया जाँच करके सही 6 अंकों का पिनकोड भेजें।",
        "ta": lambda _: "இந்தப் பின்கோடு சேவைக்கு உட்பட்டது அல்ல. சரிபார்த்து சரியான 6 இலக்க பின்கோட்டை அனுப்பவும்.",
        "hinglish": lambda _: "Ye pincode serviceable nahi hai. Kripya jaanch karke sahi 6 digit ka pincode bhejein.",
    },
    "address_confirm": {
        "en": lambda p: f"Just to confirm, your new address is:\n{p['line1']}{', near ' + p['landmark'] if p.get('landmark') else ''}{', ' + p['city'] if p.get('city') else ''} - {p['pincode']}.\nIs that correct?",
        "hi": lambda p: f"पक्का करने के लिए, आपका नया पता है:\n{p['line1']}{', ' + p['landmark'] + ' के पास' if p.get('landmark') else ''}{', ' + p['city'] if p.get('city') else ''} - {p['pincode']}।\nक्या यह सही है?",
        "ta": lambda p: f"உறுதிப்படுத்த, உங்கள் புதிய முகவரி:\n{p['line1']}{', ' + p['landmark'] + ' அருகில்' if p.get('landmark') else ''}{', ' + p['city'] if p.get('city') else ''} - {p['pincode']}.\nசரியாக உள்ளதா?",
        "hinglish": lambda p: f"Confirm karne ke liye, aapka naya address hai:\n{p['line1']}{', ' + p['landmark'] + ' ke paas' if p.get('landmark') else ''}{', ' + p['city'] if p.get('city') else ''} - {p['pincode']}.\nKya ye sahi hai?",
    },
    "reattempt_confirm": {
        "en": lambda p: f"Just to confirm: {p['brand']} delivery on {p['date']}, {p['slot']}. Shall I book it?",
        "hi": lambda p: f"पक्का करने के लिए: {p['brand']} डिलीवरी {p['date']} को, {p['slot']}। क्या मैं इसे बुक करूँ?",
        "ta": lambda p: f"உறுதிப்படுத்த: {p['brand']} டெலிவரி {p['date']}, {p['slot']}. முன்பதிவு செய்யட்டுமா?",
        "hinglish": lambda p: f"Confirm karne ke liye: {p['brand']} delivery {p['date']} ko, {p['slot']}. Book kar doon?",
    },
    "date_invalid": {
        "en": lambda p: f"We can't deliver on {p['date']}. The nearest available day is {p['altDate']}. Shall I book {p['altDate']}, {p['slot']}?",
        "hi": lambda p: f"{p['date']} को डिलीवरी संभव नहीं है। सबसे नज़दीकी उपलब्ध दिन {p['altDate']} है। क्या मैं {p['altDate']}, {p['slot']} बुक करूँ?",
        "ta": lambda p: f"{p['date']} அன்று டெலிவரி முடியாது. அருகிலுள்ள கிடைக்கும் நாள் {p['altDate']}. {p['altDate']}, {p['slot']} முன்பதிவு செய்யட்டுமா?",
        "hinglish": lambda p: f"{p['date']} ko delivery possible nahi hai. Sabse nazdeeki available din {p['altDate']} hai. Kya main {p['altDate']}, {p['slot']} book kar doon?",
    },
    "date_invalid_no_slot": {
        "en": lambda p: f"We can't deliver on {p['date']}. The nearest available day is {p['altDate']}. Which slot works — morning, afternoon or evening?",
        "hi": lambda p: f"{p['date']} को डिलीवरी संभव नहीं है। सबसे नज़दीकी उपलब्ध दिन {p['altDate']} है। कौन सा समय ठीक रहेगा — सुबह, दोपहर या शाम?",
        "ta": lambda p: f"{p['date']} அன்று டெலிவரி முடியாது. அருகிலுள்ள கிடைக்கும் நாள் {p['altDate']}. எந்த நேரம் வசதியாக இருக்கும் — காலை, மதியம் அல்லது மாலை?",
        "hinglish": lambda p: f"{p['date']} ko delivery possible nahi hai. Sabse nazdeeki available din {p['altDate']} hai. Kaun sa time theek rahega — subah, dopahar ya shaam?",
    },
    "prepaid_confirm": {
        "en": lambda p: f"You can pay online for your {p['brand']} order. I'll switch it to prepaid and send you the payment link. Shall I?",
        "hi": lambda p: f"आप अपने {p['brand']} ऑर्डर के लिए ऑनलाइन भुगतान कर सकते हैं। मैं इसे प्रीपेड में बदलकर भुगतान लिंक भेज दूँगा। क्या मैं ऐसा करूँ?",
        "ta": lambda p: f"உங்கள் {p['brand']} ஆர்டருக்கு நீங்கள் ஆன்லைனில் பணம் செலுத்தலாம். நான் அதை ப்ரீபெய்டு ஆக மாற்றி பணம் செலுத்தும் இணைப்பை அனுப்புகிறேன். செய்யட்டுமா?",
        "hinglish": lambda p: f"Aap apne {p['brand']} order ke liye online payment kar sakte hain. Main ise prepaid mein badalkar payment link bhej doonga. Kar doon?",
    },
    "rto_confirm": {
        "en": lambda p: f"Understood. I'll mark your {p['brand']} order for return to the seller. Just to confirm, you don't want this delivery. Is that correct?",
        "hi": lambda p: f"समझ गया। मैं आपके {p['brand']} ऑर्डर को विक्रेता को वापस भेजने के लिए चिह्नित कर दूँगा। पक्का करने के लिए, आपको यह डिलीवरी नहीं चाहिए। क्या यह सही है?",
        "ta": lambda p: f"புரிந்தது. உங்கள் {p['brand']} ஆர்டரை விற்பனையாளருக்குத் திருப்பி அனுப்ப நான் குறிக்கிறேன். உறுதிப்படுத்த, உங்களுக்கு இந்த டெலிவரி வேண்டாம். சரியாக உள்ளதா?",
        "hinglish": lambda p: f"Samajh gaya. Main aapke {p['brand']} order ko seller ko wapas bhejne ke liye mark kar doonga. Confirm karne ke liye, aapko ye delivery nahi chahiye. Kya ye sahi hai?",
    },
    "opt_out_confirm": {
        "en": lambda _: "Understood. I've opted you out of Dellivery messages. You won't hear from us again. For help with this order, contact Dellivery support.",
        "hi": lambda _: "समझ गया। मैंने आपको Dellivery संदेशों से बाहर कर दिया है। अब आपको हमारा कोई संदेश नहीं मिलेगा। इस ऑर्डर में मदद के लिए Dellivery सपोर्ट से संपर्क करें।",
        "ta": lambda _: "புரிந்தது. உங்களை Dellivery செய்திகளிலிருந்து விலக்கிவிட்டேன். இனி நாங்கள் உங்களுக்கு செய்தி அனுப்ப மாட்டோம். இந்த ஆர்டரில் உதவிக்கு Dellivery ஆதரவை தொடர்பு கொள்ளவும்.",
        "hinglish": lambda _: "Samajh gaya. Maine aapko Dellivery messages se opt out kar diya hai. Ab aapko humara koi message nahi milega. Is order mein madad ke liye Dellivery support se sampark karein.",
    },
    "abuse_close": {
        "en": lambda _: "I understand. I'll close this conversation now. If you need help with your delivery, contact Dellivery support.",
        "hi": lambda _: "मैं समझता हूँ। मैं यह बातचीत अब बंद कर रहा हूँ। अगर आपको अपनी डिलीवरी में मदद चाहिए तो Dellivery सपोर्ट से संपर्क करें।",
        "ta": lambda _: "புரிந்தது. இந்த உரையாடலை இப்போது நிறைவு செய்கிறேன். உங்கள் டெலிவரியில் உதவி தேவைப்பட்டால் Dellivery ஆதரவை தொடர்பு கொள்ளவும்.",
        "hinglish": lambda _: "Main samajhta hoon. Main ye baat-chit ab band kar raha hoon. Agar aapko apni delivery mein madad chahiye to Dellivery support se sampark karein.",
    },
    "redirect": {
        "en": lambda p: f"I can only help with your {p['brand']} delivery. Should we reschedule it, or is there an address problem?",
        "hi": lambda p: f"मैं केवल आपकी {p['brand']} डिलीवरी में मदद कर सकता हूँ। क्या हम इसे फिर से शेड्यूल करें, या पते में कोई समस्या है?",
        "ta": lambda p: f"நான் உங்கள் {p['brand']} டெலிவரியில் மட்டுமே உதவ முடியும். மீண்டும் திட்டமிடலாமா, அல்லது முகவரியில் பிரச்சனை உள்ளதா?",
        "hinglish": lambda p: f"Main sirf aapki {p['brand']} delivery mein madad kar sakta hoon. Kya hum ise dobara schedule karein, ya address mein koi problem hai?",
    },
    "no_promise": {
        "en": lambda _: "I can't offer a discount or a refund. I can reschedule the delivery, correct the address, or arrange a return. Which would you like?",
        "hi": lambda _: "मैं छूट या रिफ़ंड नहीं दे सकता। मैं डिलीवरी फिर से शेड्यूल कर सकता हूँ, पता ठीक कर सकता हूँ, या वापसी की व्यवस्था कर सकता हूँ। आप क्या चाहेंगे?",
        "ta": lambda _: "நான் தள்ளுபடி அல்லது ரிஃபண்ட் வழங்க முடியாது. டெலிவரியை மீண்டும் திட்டமிடலாம், முகவரியை திருத்தலாம், அல்லது திருப்பி அனுப்பலாம். எது வேண்டும்?",
        "hinglish": lambda _: "Main discount ya refund nahi de sakta. Main delivery dobara schedule kar sakta hoon, address theek kar sakta hoon, ya return ka intezam kar sakta hoon. Aap kya chahenge?",
    },
    "reminder": {
        "en": lambda p: f"Hi {p['name']}, following up on your {p['brand']} order ({p['item']}). We're holding the delivery. Reply with a convenient day and slot, or tell us if you'd like a return.",
        "hi": lambda p: f"नमस्ते {p['name']}, आपके {p['brand']} ऑर्डर ({p['item']}) के बारे में दोबारा संपर्क। हम डिलीवरी रोके हुए हैं। कृपया सुविधाजनक दिन और समय बताएँ, या बताएँ अगर आप वापसी चाहते हैं।",
        "ta": lambda p: f"வணக்கம் {p['name']}, உங்கள் {p['brand']} ஆர்டர் ({p['item']}) பற்றிய பின்தொடர்தல். டெலிவரியை நிறுத்தி வைத்துள்ளோம். வசதியான நாள் மற்றும் நேரத்தை பதிலளிக்கவும், அல்லது திருப்பி அனுப்ப விரும்பினால் சொல்லவும்.",
        "hinglish": lambda p: f"Hi {p['name']}, aapke {p['brand']} order ({p['item']}) ke baare mein dobara sampark. Hum delivery roke hue hain. Kripya suvidhajanak din aur time batayein, ya bata dein agar aap return chahte hain.",
    },
    "resolved_reattempt": {
        "en": lambda p: f"Done! Your {p['brand']} delivery is booked for {p['date']}, {p['slot']}.{p['paymentLine']}",
        "hi": lambda p: f"हो गया! आपकी {p['brand']} डिलीवरी {p['date']} को, {p['slot']} के लिए बुक है।{p['paymentLine']}",
        "ta": lambda p: f"முடிந்தது! உங்கள் {p['brand']} டெலிவரி {p['date']}, {p['slot']} க்கு முன்பதிவு செய்யப்பட்டது.{p['paymentLine']}",
        "hinglish": lambda p: f"Ho gaya! Aapki {p['brand']} delivery {p['date']} ko, {p['slot']} ke liye book hai.{p['paymentLine']}",
    },
    "resolved_address": {
        "en": lambda p: f"Address updated. We'll use it for the next delivery attempt.{p['paymentLine']}",
        "hi": lambda p: f"पता अपडेट हो गया। अगली डिलीवरी के लिए हम इसका उपयोग करेंगे।{p['paymentLine']}",
        "ta": lambda p: f"முகவரி புதுப்பிக்கப்பட்டது. அடுத்த டெலிவரிக்கு இதைப் பயன்படுத்துவோம்.{p['paymentLine']}",
        "hinglish": lambda p: f"Address update ho gaya. Agli delivery ke liye hum iska use karenge.{p['paymentLine']}",
    },
    "resolved_prepaid": {
        "en": lambda p: f"Done! Your order is now prepaid. Pay here: {p['link']} We'll re-attempt after the payment.",
        "hi": lambda p: f"हो गया! आपका ऑर्डर अब प्रीपेड है। यहाँ भुगतान करें: {p['link']} भुगतान के बाद हम दोबारा कोशिश करेंगे।",
        "ta": lambda p: f"முடிந்தது! உங்கள் ஆர்டர் இப்போது ப்ரீபெய்டு. இங்கே பணம் செலுத்தவும்: {p['link']} பணம் செலுத்திய பிறகு மீண்டும் முயற்சிப்போம்.",
        "hinglish": lambda p: f"Ho gaya! Aapka order ab prepaid hai. Yahan payment karein: {p['link']} Payment ke baad hum dobara try karenge.",
    },
    "resolved_rto": {
        "en": lambda p: f"Done. Your {p['brand']} order is marked for return to the seller.",
        "hi": lambda p: f"हो गया। आपका {p['brand']} ऑर्डर विक्रेता को वापस भेजने के लिए चिह्नित है।",
        "ta": lambda p: f"முடிந்தது. உங்கள் {p['brand']} ஆர்டர் விற்பனையாளருக்குத் திருப்பி அனுப்ப குறிக்கப்பட்டது.",
        "hinglish": lambda p: f"Ho gaya. Aapka {p['brand']} order seller ko wapas bhejne ke liye mark hai.",
    },
    "action_not_allowed": {
        "en": lambda p: f"I can't do that for {p['brand']}. I can reschedule the delivery, correct the address, or arrange a return.",
        "hi": lambda p: f"{p['brand']} के लिए मैं यह नहीं कर सकता। मैं डिलीवरी फिर से शेड्यूल कर सकता हूँ, पता ठीक कर सकता हूँ, या वापसी की व्यवस्था कर सकता हूँ।",
        "ta": lambda p: f"{p['brand']} க்கு நான் இதைச் செய்ய முடியாது. டெலிவரியை மீண்டும் திட்டமிடலாம், முகவரியை திருத்தலாம், அல்லது திருப்பி அனுப்பலாம்.",
        "hinglish": lambda p: f"{p['brand']} ke liye main ye nahi kar sakta. Main delivery dobara schedule kar sakta hoon, address theek kar sakta hoon, ya return ka intezam kar sakta hoon.",
    },
    "write_failed": {
        "en": lambda _: "I couldn't update our system just now. Our team will call you shortly to confirm. Sorry for the trouble.",
        "hi": lambda _: "अभी हमारे सिस्टम में अपडेट नहीं हो पाया। हमारी टीम जल्द ही आपको कॉल करके पक्का करेगी। असुविधा के लिए खेद है।",
        "ta": lambda _: "இப்போது எங்கள் அமைப்பை புதுப்பிக்க முடியவில்லை. எங்கள் அணி உடனே உங்களை அழைத்து உறுதிப்படுத்தும். சிரமத்திற்கு மன்னிக்கவும்.",
        "hinglish": lambda _: "Abhi humare system mein update nahi ho paya. Hamari team jald hi aapko call karke confirm karegi. Asuvidha ke liye khed hai.",
    },
    "fallback": {
        "en": lambda _: "Sorry, I didn't get that. I can help with rescheduling, correcting the address, paying online, or returning the order. What would you like?",
        "hi": lambda _: "माफ़ कीजिए, मुझे समझ नहीं आया। मैं डिलीवरी फिर से शेड्यूल करने, पता ठीक करने, ऑनलाइन भुगतान या वापसी में मदद कर सकता हूँ। आप क्या चाहेंगे?",
        "ta": lambda _: "மன்னிக்கவும், எனக்குப் புரியவில்லை. டெலிவரியை மீண்டும் திட்டமிடவும், முகவரியைத் திருத்தவும், ஆன்லைனில் பணம் செலுத்தவும், அல்லது திருப்பி அனுப்பவும் நான் உதவ முடியும். என்ன வேண்டும்?",
        "hinglish": lambda _: "Maaf kijiye, mujhe samajh nahi aaya. Main delivery dobara schedule karne, address theek karne, online payment ya return mein madad kar sakta hoon. Aap kya chahenge?",
    },
    "clarify_slot": {
        "en": lambda _: "Which slot works better — morning, afternoon or evening?",
        "hi": lambda _: "कौन सा समय बेहतर है — सुबह, दोपहर या शाम?",
        "ta": lambda _: "எந்த நேரம் சிறந்தது — காலை, மதியம் அல்லது மாலை?",
        "hinglish": lambda _: "Kaun sa time better hai — subah, dopahar ya shaam?",
    },
    "ops_handoff": {
        "en": lambda _: "No reply from the customer after one reminder. Handed to the NDR desk.",
        "hi": lambda _: "एक रिमाइंडर के बाद ग्राहक से कोई जवाब नहीं। NDR डेस्क को सौंपा गया।",
        "ta": lambda _: "ஒரு நினைவூட்டலுக்குப் பிறகும் வாடிக்கையாளரிடமிருந்து பதில் இல்லை. NDR டெஸ்க்கிடம் ஒப்படைக்கப்பட்டது.",
        "hinglish": lambda _: "Ek reminder ke baad customer se koi jawab nahi. NDR desk ko saunpa gaya.",
    },
}


def template(key: str, lang: str, params: dict[str, Any] | None = None) -> str:
    group = T.get(key)
    if not group:
        raise ValueError(f"Unknown template: {key}")
    fn = group.get(lang) or group["en"]
    return fn(params or {})


def build_opener(reason_code: str | None, lang: str, params: dict[str, Any]) -> str:
    reason_map = {
        "CUSTOMER_NOT_REACHABLE": "opener_unreachable",
        "ADDRESS_ISSUE": "opener_address",
        "CUSTOMER_REFUSED": "opener_refused",
        "COD_NOT_READY": "opener_cod",
        "FUTURE_DELIVERY_REQUESTED": "opener_future",
    }
    dates = valid_reattempt_dates()
    last_date = format_date_human(dates[-1] if dates else None, lang)
    merged = {**params, "lastDate": last_date}
    text = template(reason_map.get(reason_code or "", "opener_unreachable"), lang, merged)
    tone = params.get("tone")
    if tone == "formal" and lang == "en":
        text = re.sub(r"^Hi ", "Hello ", text)
    elif tone == "short":
        sentences = re.split(r"(?<=[.?!।])\s+", text)
        text = " ".join(sentences[:2])
    if params.get("signature"):
        text = f"{text}\n— {params['signature']}"
    return text


def resolution_message(action: str, lang: str, params: dict[str, Any]) -> str:
    mapping = {
        "reattempt": "resolved_reattempt",
        "address_update": "resolved_address",
        "prepaid": "resolved_prepaid",
        "rto": "resolved_rto",
    }
    return template(mapping.get(action, "fallback"), lang, params)
