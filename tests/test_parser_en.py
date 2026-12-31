"""[volk] English unit parsing."""
import pytest

from app.main import parse_ingredient as p


@pytest.mark.parametrize("text,qty,unit,name,note", [
    ("2 cups all-purpose flour", 2, "cup", "all-purpose flour", ""),
    ("1 ½ teaspoons fine sea salt", 1.5, "tsp", "fine sea salt", ""),
    ("1½ tbsp honey", 1.5, "tbsp", "honey", ""),
    ("3 Tbsp. Chives, chopped fine", 3, "tbsp", "Chives", "chopped fine"),
    ("5 cloves garlic - minced", 5, "clove", "garlic", "minced"),
    ("4 15-ounce cans chickpeas - drained", 4, "can", "chickpeas", "drained, 15-ounce"),
    ("1 (20 ounce) can crushed pineapple with juice", 1, "can", "crushed pineapple with juice", "20 ounce"),
    ("2 (4-ounce) tins sardines packed in olive oil", 2, "can", "sardines packed in olive oil", "4-ounce"),
    ("1 can (454 g) chickpeas, drained, liquid reserved", 1, "can", "chickpeas", "drained, liquid reserved, 454 g"),
    ("15-ounce can black beans", 1, "can", "black beans", "15-ounce"),
    ("200g ricotta", 200, "g", "ricotta", ""),
    ("3-4 pounds short ribs", 4, "lb", "short ribs", ""),
    ("1 1/2 to 2 pounds of chicken breast", 2, "lb", "chicken breast", ""),
    ("1 1/2 cups/200 grams fresh blueberries", 1.5, "cup", "fresh blueberries", ""),
    ("3 1/2 c. flour", 3.5, "cup", "flour", ""),
    ("3 ribs celery and leaves - diced", 3, "stalk", "celery and leaves", "diced"),
    ("2 large eggs", 2, None, "large eggs", ""),
    ("salt and pepper - to taste", None, None, "salt and pepper", "to taste"),
    ("1 large garlic clove", 1, None, "large garlic clove", ""),
])
def test_english(text, qty, unit, name, note):
    r = p(text)
    assert (r["quantity"], r["unit"], r["name"], r["notes"]) == (qty, unit, name, note)


def test_spanish_still_works():
    assert p("2 tazas de harina")["unit"] == "taza"
    assert p("una pizca de sal") == {"quantity": 1, "unit": "pizca", "name": "sal", "notes": ""}
    assert p("200 gr de azúcar")["unit"] == "g"
    assert p("sal al gusto")["notes"] == "al gusto"
