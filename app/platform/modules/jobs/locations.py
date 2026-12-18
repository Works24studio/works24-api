from __future__ import annotations

INDIA_STATES_AND_CITIES: dict[str, list[str]] = {
    "Delhi NCR": ["New Delhi", "Delhi", "Gurugram", "Noida", "Greater Noida", "Faridabad", "Ghaziabad"],
    "Maharashtra": ["Mumbai", "Pune", "Nagpur", "Thane", "Navi Mumbai", "Nashik", "Aurangabad", "Solapur", "Kolhapur"],
    "Karnataka": ["Bengaluru", "Mysuru", "Mangaluru", "Hubballi", "Belagavi", "Kalaburagi"],
    "Telangana": ["Hyderabad", "Warangal", "Nizamabad", "Karimnagar", "Khammam"],
    "Tamil Nadu": ["Chennai", "Coimbatore", "Madurai", "Tiruchirappalli", "Salem", "Vellore", "Erode"],
    "Gujarat": ["Ahmedabad", "Surat", "Vadodara", "Rajkot", "Gandhinagar", "Bhavnagar", "Jamnagar"],
    "Uttar Pradesh": ["Lucknow", "Noida", "Greater Noida", "Ghaziabad", "Kanpur", "Agra", "Varanasi", "Prayagraj", "Meerut"],
    "West Bengal": ["Kolkata", "Howrah", "Siliguri", "Durgapur", "Asansol"],
    "Rajasthan": ["Jaipur", "Jodhpur", "Udaipur", "Kota", "Ajmer", "Bikaner"],
    "Haryana": ["Gurugram", "Faridabad", "Panchkula", "Panipat", "Ambala", "Rohtak", "Hisar", "Karnal"],
    "Punjab": ["Chandigarh", "Mohali", "Ludhiana", "Amritsar", "Jalandhar", "Patiala"],
    "Kerala": ["Kochi", "Thiruvananthapuram", "Kozhikode", "Thrissur", "Kollam"],
    "Madhya Pradesh": ["Indore", "Bhopal", "Jabalpur", "Gwalior", "Ujjain"],
    "Andhra Pradesh": ["Visakhapatnam", "Vijayawada", "Guntur", "Tirupati", "Kakinada", "Nellore"],
    "Bihar": ["Patna", "Gaya", "Muzaffarpur", "Bhagalpur"],
    "Odisha": ["Bhubaneswar", "Cuttack", "Rourkela", "Puri"],
    "Jharkhand": ["Ranchi", "Jamshedpur", "Dhanbad", "Bokaro"],
    "Assam": ["Guwahati", "Silchar", "Dibrugarh", "Jorhat"],
    "Chhattisgarh": ["Raipur", "Bilaspur", "Durg", "Bhilai"],
    "Uttarakhand": ["Dehradun", "Haridwar", "Roorkee", "Haldwani", "Nainital"],
    "Himachal Pradesh": ["Shimla", "Dharamshala", "Solan", "Baddi", "Mandi"],
    "Goa": ["Panaji", "Margao", "Vasco da Gama", "Mapusa"],
    "Jammu & Kashmir": ["Srinagar", "Jammu", "Anantnag"],
    "Chandigarh": ["Chandigarh"],
    "Puducherry": ["Puducherry", "Karaikal"],
    "Tripura": ["Agartala"],
    "Meghalaya": ["Shillong"],
    "Manipur": ["Imphal"],
    "Nagaland": ["Kohima", "Dimapur"],
    "Arunachal Pradesh": ["Itanagar"],
    "Mizoram": ["Aizawl"],
    "Sikkim": ["Gangtok"],
    "Ladakh": ["Leh", "Kargil"],
    "Andaman & Nicobar": ["Port Blair"],
    "Dadra & Nagar Haveli and Daman & Diu": ["Daman", "Silvassa"],
    "Lakshadweep": ["Kavaratti"],
}

CITY_ALIASES: dict[str, list[str]] = {
    "bengaluru": ["bengaluru", "bangalore"],
    "bangalore": ["bengaluru", "bangalore"],
    "gurugram": ["gurugram", "gurgaon"],
    "gurgaon": ["gurugram", "gurgaon"],
    "mumbai": ["mumbai", "bombay", "navi mumbai", "thane"],
    "kolkata": ["kolkata", "calcutta"],
    "chennai": ["chennai", "madras"],
    "pune": ["pune", "poona"],
    "kochi": ["kochi", "cochin"],
    "thiruvananthapuram": ["thiruvananthapuram", "trivandrum"],
    "mysuru": ["mysuru", "mysore"],
    "vadodara": ["vadodara", "baroda"],
    "visakhapatnam": ["visakhapatnam", "vizag"],
    "prayagraj": ["prayagraj", "allahabad"],
    "delhi": ["delhi", "new delhi", "delhi ncr"],
    "new delhi": ["new delhi", "delhi", "delhi ncr"],
}


def expand_location_terms(location: str | None = None, state: str | None = None) -> list[str]:
    """Expands a state, metro cluster, or city alias into all searchable location terms."""
    terms: set[str] = set()

    def _add_city_with_aliases(city_name: str) -> None:
        clean = city_name.strip()
        if not clean:
            return
        terms.add(clean)
        for alias in CITY_ALIASES.get(clean.lower(), []):
            terms.add(alias)

    if state and state.strip():
        st_clean = state.strip()
        terms.add(st_clean)
        for st_key, cities in INDIA_STATES_AND_CITIES.items():
            if st_key.lower() == st_clean.lower():
                for c in cities:
                    _add_city_with_aliases(c)
                break

    if location and location.strip():
        loc_clean = location.strip()
        loc_lower = loc_clean.lower()
        # Check if location itself is a state / metro cluster
        matched_state = False
        for st_key, cities in INDIA_STATES_AND_CITIES.items():
            if st_key.lower() == loc_lower:
                terms.add(st_key)
                for c in cities:
                    _add_city_with_aliases(c)
                matched_state = True
                break
        if not matched_state:
            _add_city_with_aliases(loc_clean)

    return sorted(terms)