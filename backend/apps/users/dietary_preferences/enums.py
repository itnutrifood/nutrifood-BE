from enum import StrEnum


class DietType(StrEnum):
    BALANCED = "balanced"
    KETO = "keto"
    PALEO = "paleo"
    VEGETARIAN = "vegetarian"
    VEGAN = "vegan"
    MEDITERRANEAN = "mediterranean"
    LOW_CARB = "low_carb"
    HIGH_PROTEIN = "high_protein"
