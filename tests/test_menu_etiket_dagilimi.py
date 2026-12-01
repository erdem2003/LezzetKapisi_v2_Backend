"""
Test raporu #5 — menü yorum dağılımı [kötü, iyi, belirsiz]: yorum başına en fazla 1'er.
NLP artık çok-konulu yorumda tüm şikâyetleri döndürdüğü için fazladan sorun etiketleri
"belirsiz"i şişirmemeli.
"""

from services.menu.repository.menu_repo import _menu_dagilim


def test_cok_sorunlu_yorum_bir_kez_kotu_sayilir():
    assert _menu_dagilim([2, 3, 5]) == [1, 0, 0]


def test_tek_sorun_ve_olumlu():
    assert _menu_dagilim([2]) == [1, 0, 0]
    assert _menu_dagilim([6]) == [0, 1, 0]


def test_karisik_yorum_hem_kotu_hem_iyi():
    assert _menu_dagilim([5, 6]) == [1, 1, 0]


def test_belirsiz_yalniz_tek_basinaysa():
    assert _menu_dagilim([7]) == [0, 0, 1]
    assert _menu_dagilim([2, 7]) == [1, 0, 0]
