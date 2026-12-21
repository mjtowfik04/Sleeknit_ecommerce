"""Delivery Address-এর structured district (free text না)। ঢাকার ভিতরে/বাইরে এখান থেকেই ঠিক হয়।"""

DISTRICTS = [
    "Bagerhat", "Bandarban", "Barguna", "Barishal", "Bhola", "Bogura", "Brahmanbaria",
    "Chandpur", "Chapainawabganj", "Chattogram", "Chuadanga", "Cox's Bazar", "Cumilla",
    "Dhaka", "Dinajpur", "Faridpur", "Feni", "Gaibandha", "Gazipur", "Gopalganj",
    "Habiganj", "Jamalpur", "Jashore", "Jhalokathi", "Jhenaidah", "Joypurhat",
    "Khagrachhari", "Khulna", "Kishoreganj", "Kurigram", "Kushtia", "Lakshmipur",
    "Lalmonirhat", "Madaripur", "Magura", "Manikganj", "Meherpur", "Moulvibazar",
    "Munshiganj", "Mymensingh", "Naogaon", "Narail", "Narayanganj", "Narsingdi",
    "Natore", "Netrokona", "Nilphamari", "Noakhali", "Pabna", "Panchagarh",
    "Patuakhali", "Pirojpur", "Rajbari", "Rajshahi", "Rangamati", "Rangpur",
    "Satkhira", "Shariatpur", "Sherpur", "Sirajganj", "Sunamganj", "Sylhet",
    "Tangail", "Thakurgaon",
]

_BY_KEY = {name.casefold(): name for name in DISTRICTS}
# চালু বানান/ভাষার বিকল্প
_BY_KEY.update({
    "ঢাকা": "Dhaka", "barisal": "Barishal", "bogra": "Bogura", "chittagong": "Chattogram",
    "comilla": "Cumilla", "jessore": "Jashore", "coxs bazar": "Cox's Bazar",
    "cox’s bazar": "Cox's Bazar", "nawabganj": "Chapainawabganj",
    "moulvibazar": "Moulvibazar", "maulvibazar": "Moulvibazar",
})

INSIDE_DHAKA = "Dhaka"


def normalize_district(value):
    """যেকোনো বড়/ছোট হাতের বা চালু বানান থেকে মান্য নাম; অচেনা হলে None"""
    key = " ".join(str(value or "").split()).casefold()
    return _BY_KEY.get(key)
