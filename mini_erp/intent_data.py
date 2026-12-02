"""Generator danych treningowych dla mikro-modelu Pieseła: szablony polskich pytan + podstawienia (klienci, towary,
okresy, moduly) + 'psucie' tekstu (literowki, brak ogonkow, wtracenia). Deterministyczny (seed)."""
from __future__ import annotations

import random

INTENTS = ["greet", "thanks", "who", "joke", "debt", "stock", "runout", "price", "sales", "buy", "todo", "calendar",
           "offers", "orders", "health", "open", "production", "recipe", "cost", "canmake", "profit", "topclients", "other"]
TABS = ["naleznosci", "sprzedaz", "magazyn", "zakupy", "klienci", "oferty", "ogloszenia", "kalendarz", "prognoza", "wycena",
        "etykiety", "zdrowie", "pulpit", "produkcja", "receptury", "cennik", "zamowienia", "zobowiazania", "flota",
        "inwentaryzacja", "korekty", "rentownosc"]

LABEL_NAMES = {
    "debt": "Należności — kto ile wisi", "stock": "Stan magazynowy", "runout": "Na ile starczy towaru", "price": "Cena towaru",
    "sales": "Sprzedaż", "buy": "Zakupy i wydatki", "todo": "Co dziś do zrobienia", "calendar": "Kalendarz i terminy",
    "offers": "Oferty", "orders": "Zamówienia", "health": "Błędy w danych", "open": "Otwórz moduł", "greet": "Powitanie",
    "production": "Produkcja — ile wyprodukowano", "recipe": "Receptura produktu", "cost": "Koszt wytworzenia produktu",
    "canmake": "Ile mogę wyprodukować", "profit": "Marża i opłacalność", "topclients": "Najlepsi klienci",
    "thanks": "Podziękowanie", "who": "Co umiesz", "joke": "Żart", "other": "Szukaj klienta lub towaru",
}

CLIENTS = ["Kowalski", "Jan Kowalski", "Nowak", "Anna Nowak", "Wiśniewski Meble", "Zielińska", "firma Budex", "Kamiński", "Lewandowska",
           "Stolarnia Dąbrowski", "Mazur", "Piotrowski", "Krawczyk", "Olszewski", "Wójcik", "Kaczmarek", "Pawlak", "Michalski", "Adamczyk",
           "Dudek", "Zając", "Król", "Wieczorek", "Jabłoński", "Majewski", "Sikora", "Baran", "Rutkowski", "Szymański", "Woźniak",
           "Marek", "pan Adam", "pani Ewa", "Brzozowski", "Meble-Pol", "Dom i Ogród", "Auto Serwis Kowal", "Hurtownia Drewna", "Zbyszek", "Kasia"]
ITEMS = ["szafka kuchenna", "szafki", "szafek", "stół dębowy", "stołu", "stoły", "deska sosnowa", "desek", "deski", "krzesło", "krzeseł",
         "krzesła", "półka", "półek", "półki", "śruby", "śrub", "wkręty", "wkrętów", "klej do drewna", "kleju", "lakier", "lakieru",
         "płyta MDF", "płyt", "okleina", "okleiny", "zawiasy", "zawiasów", "uchwyty", "uchwytów", "blat", "blatów", "fronty", "frontów",
         "nóżki", "nóżek", "komoda", "komód", "regał", "regałów", "biurko", "biurek", "łóżko", "łóżek", "kołki", "kołków", "farba", "farby"]
PERIODS = ["dziś", "dzisiaj", "wczoraj", "w tym tygodniu", "w tym miesiącu", "w zeszłym miesiącu", "w tym roku", "w zeszłym tygodniu",
           "od początku roku", "w ostatnim miesiącu", "w poprzednim miesiącu", "w zeszłym roku", "ostatnio", "w listopadzie", "w tym kwartale"]
TAB_WORDS = {
    "naleznosci": ["należności", "należnościach", "zaległości", "rozliczenia klientów"], "sprzedaz": ["sprzedaż", "sprzedaży", "faktury sprzedaży", "fakturowanie"],
    "magazyn": ["magazyn", "magazynu", "stany magazynowe", "towary"], "zakupy": ["zakupy", "zakupów", "kupione towary"],
    "klienci": ["klientów", "klienci", "kartoteka klientów", "kontrahenci"], "oferty": ["oferty", "ofert", "wyceny dla klientów"],
    "ogloszenia": ["ogłoszenia", "ogłoszeń", "generator ogłoszeń", "allegro olx"], "kalendarz": ["kalendarz", "kalendarza", "terminarz"],
    "prognoza": ["prognozę", "prognoza zapasu", "prognozy"], "wycena": ["wycenę", "kalkulator wyceny", "wycena produktu"],
    "etykiety": ["etykiety", "etykiet", "kody kreskowe", "drukowanie etykiet"], "zdrowie": ["zdrowie bazy", "kontrolę danych", "spójność danych"],
    "pulpit": ["pulpit", "dashboard", "ekran główny", "stronę główną"], "produkcja": ["produkcję", "produkcja", "historię produkcji"],
    "receptury": ["receptury", "receptur", "składniki produktów"], "cennik": ["cennik", "cennika", "ceny"], "zamowienia": ["zamówienia", "zamówień", "zamówienia klientów"],
    "zobowiazania": ["zobowiązania", "zobowiązań", "faktury do zapłacenia", "płatności dla dostawców"], "flota": ["flotę", "pojazdy", "samochody"],
    "inwentaryzacja": ["inwentaryzację", "spis z natury", "inwentaryzacja"], "korekty": ["korekty", "zwroty", "faktury korygujące"],
    "rentownosc": ["rentowność", "rentowności", "zyskowność produktów"],
}

# szablony: {c} klient, {i} towar, {p} okres, {t} modul
T: dict[str, list[str]] = {
    "greet": ["cześć", "hej", "witaj", "dzień dobry", "dobry wieczór", "siema", "hejka", "cześć pieseł", "hej pieseł", "jesteś tam", "halo",
              "dobry wieczór pieseł", "dzień dobry pieseł", "elo", "czołem", "hej co słychać", "co tam", "jak się masz"],
    "thanks": ["dzięki", "dziękuję", "dziękuję bardzo", "wielkie dzięki", "super dzięki", "dzięki pieseł", "thx", "dzięki za pomoc", "świetnie dziękuję",
               "ok dzięki", "extra dzięki", "dziękuję ci", "dobra robota", "fajnie dzięki", "super", "to miło", "doceniam", "bardzo pomocne", "świetna robota", "wdzięczny", "pomogłeś mi", "tak trzymaj", "git dzięki", "perfekcyjnie", "miło że pomagasz", "o to chodziło", "dokładnie tego chciałem", "super, to mi wystarczy", "okej, to mi wystarczy", "dobra, to wszystko", "to już wszystko dziękuję", "wystarczy dzięki", "to by było na tyle dzięki", "świetnie, to mi wystarczy", "ok, to mi pomogło", "rewelacja, dzięki"],
    "who": ["kim jesteś", "co umiesz", "co potrafisz", "w czym możesz mi pomóc", "pomoc", "help", "jak się nazywasz", "co możesz zrobić",
            "co umiesz robić", "jak z tobą rozmawiać", "o co mogę cię zapytać", "jakie masz funkcje", "w czym jesteś dobry", "w czym jesteś najlepszy", "co jest twoją specjalnością", "na czym się znasz", "z czym sobie radzisz", "w czym mi pomożesz", "czym się zajmujesz", "do czego służysz", "opowiedz o sobie",
            "co ty właściwie robisz", "pokaż co umiesz", "jakie pytania rozumiesz", "w czym pomagasz", "jak mam cię używać", "jak z tobą pracować", "wytłumacz jak z tobą rozmawiać", "co mogę ci pisać", "instrukcja", "podpowiedz jak z ciebie korzystać", "jakie komendy znasz", "co tu można zrobić", "jakie masz możliwości", "co potrafisz zrobić dla mnie", "czego mogę od ciebie oczekiwać", "do czego mi się przydasz", "jak z ciebie korzystać", "przedstaw się", "co jeszcze robisz"],
    "joke": ["opowiedz żart", "powiedz dowcip", "rozśmiesz mnie", "masz jakiś żart", "jakiś dowcip", "żart proszę", "opowiedz coś śmiesznego",
             "znasz jakiś kawał", "rozweseł mnie", "dawaj żart", "zażartuj", "powiedz coś zabawnego", "poprawisz mi humor", "chcę się pośmiać", "rozbaw mnie", "dowcip na dziś", "coś na poprawę humoru", "masz jakiś kawał", "zabaw mnie", "nudzi mi się opowiedz coś śmiesznego", "żart o psie"],
    "debt": ["ile wisi {c}", "ile jest winien {c}", "ile zalega {c}", "jakie zaległości ma {c}", "ile {c} jest mi winien", "czy {c} zapłacił",
             "co z płatnościami {c}", "saldo klienta {c}", "ile jeszcze {c} musi zapłacić", "należności {c}", "dług {c}", "{c} ile mi wisi",
             "kto najwięcej wisi", "kto mi zalega", "kto jest mi winien pieniądze", "jakie mam zaległości", "ile mam nieopłaconych faktur",
             "ile mi wiszą klienci", "kto nie zapłacił", "najstarsza zaległość", "która faktura jest najbardziej przeterminowana",
             "kto najdłużej nie płaci", "ile pieniędzy czeka na wpłatę", "co wpłynie w tym tygodniu", "jakie terminy płatności mam w 7 dni",
             "ile mam do odebrania od klientów", "łączne należności", "jaki jest dług klientów", "najwięksi dłużnicy", "który klient ma największy dług", "który klient wisi najwięcej", "kto ma największe zaległości", "największy dług", "największa zaległość", "który klient jest najbardziej zadłużony", "największy dłużnik", "kto jest winien najwięcej", "czyj dług jest największy", "który klient nie płaci najdłużej", "kto zalega z płatnością",
             "czy ktoś zalega", "ile klienci są mi winni", "pokaż dłużników", "zaległe faktury", "faktury po terminie", "kto jeszcze nie zapłacił",
             "co {c} jest winien", "saldo u {c}", "jak stoi {c} z płatnościami", "jaki jest stan rozliczeń z {c}", "przeterminowane należności", "pokaż przeterminowane faktury", "kto spóźnia się z zapłatą", "kto ma przeterminowane faktury", "komu przypominać o płatności", "kto jeszcze nie przelał", "które faktury nie są opłacone", "czy {c} ma zaległości", "ile {c} powinien zapłacić"],
    "stock": ["ile mam {i}", "stan {i}", "ile zostało {i}", "ile sztuk {i}", "czy mam {i} na stanie", "ile {i} jest w magazynie", "stan magazynowy {i}",
              "ile {i} leży na półce", "sprawdź stan {i}", "mam jeszcze {i}", "ile zostało z {i}", "ile {i} mi zostało", "czy {i} jest dostępne", "czy mamy jeszcze {i}", "czy mamy {i}", "jest jeszcze {i}", "został nam jakiś {i}",
              "dostępność {i}", "jaki jest zapas {i}", "ilość {i} w magazynie", "ile jest {i}", "a ile go mam", "a ile ich mam", "ile tego zostało",
              "ile mam tego na stanie", "co mam na stanie z {i}", "pokaż stan {i}", "ile {i} zarezerwowane"],
    "runout": ["na ile dni starczy {i}", "kiedy skończy się {i}", "kiedy zabraknie {i}", "na jak długo wystarczy {i}", "co skończy się najszybciej",
               "czego zaraz zabraknie", "co mi się kończy", "co trzeba zamówić", "na ile starczy", "kiedy się skończy", "czy {i} zaraz się skończy",
               "kiedy muszę zamówić {i}", "ile dni zapasu {i}", "jak długo jeszcze mam {i}", "co się kończy w magazynie", "braki w magazynie",
               "jakie towary trzeba uzupełnić", "co powinienem dokupić", "co trzeba domówić", "co zamówić u dostawców", "czego mi brakuje", "ile czasu starczy {i}", "czy zabraknie {i}", "jakie mam braki", "co uzupełnić", "pokaż pilne braki",
               "prognoza zapasu {i}", "co się wkrótce skończy", "na ile dni wystarczy {i}", "na ile dni zapasu mam {i}", "za ile dni skończy się {i}", "ile dni wytrzyma zapas {i}", "kiedy trzeba dokupić {i}", "czy {i} wystarczy do końca tygodnia", "za ile skończą się {i}"],
    "price": ["ile kosztuje {i}", "jaka jest cena {i}", "cena {i}", "za ile sprzedaję {i}", "ile kosztują {i}", "jaka marża na {i}", "ile na {i} zarabiam",
              "po ile jest {i}", "cennik {i}", "ile liczę za {i}", "jaka cena za {i}", "ile płaciłem za {i}", "jaka jest marża {i}",
              "ile kosztuje ten produkt", "a ile kosztuje", "jaka cena", "za ile go sprzedaję", "ile za {i}", "co {i} kosztuje"],
    "sales": ["ile sprzedałem {p}", "jaka była sprzedaż {p}", "sprzedaż {p}", "przychód {p}", "ile zarobiłem {p}", "jaki mam obrót {p}", "utarg {p}",
              "ile sprzedaliśmy {p}", "ile faktur wystawiłem {p}", "jak idzie sprzedaż {p}", "ile pieniędzy wpadło {p}", "wartość sprzedaży {p}",
              "pokaż sprzedaż {p}", "ile sprzedaży {p}", "jaki przychód {p}", "ile zrobiłem kasy {p}", "ile zrobiłem na sprzedaży {p}", "sprzedałem coś {p}", "a {p}", "a sprzedaż {p}",
              "jak wyglądał {p}", "porównaj sprzedaż {p}", "ile wyszło sprzedaży {p}", "czy sprzedaż rośnie", "jaki jest przychód", "ile zarobiłem"],
    "buy": ["ile wydałem {p}", "zakupy {p}", "ile kupiłem {p}", "jakie były wydatki {p}", "ile wydaliśmy {p}", "koszty zakupów {p}", "ile za zakupy {p}",
            "suma zakupów {p}", "ile poszło na zakupy {p}", "ile poszło na materiały {p}", "na co wydałem pieniądze {p}", "ile dałem dostawcom {p}", "ile przelałem dostawcom {p}", "łączny koszt zakupów {p}", "wydatki {p}", "ile zapłaciłem dostawcom {p}", "ile kosztowały zakupy {p}",
            "jakie zakupy robiłem {p}", "ile wydałem na towar {p}", "ile wydałem", "jakie mam wydatki", "ile zakupów"],
    "todo": ["co dziś do zrobienia", "co mam do zrobienia", "co jest pilne", "od czego zacząć", "co się pali", "jakie mam zadania", "co jest na dziś",
             "co na dziś", "czym się dziś zająć", "co mam dzisiaj zrobić", "pokaż zadania", "co wymaga uwagi", "co jest najważniejsze",
             "jakie sprawy czekają", "plan dnia", "priorytety na dziś", "co dziś robimy", "z czym zacząć dzień", "podsumuj dzień", "co mi umknęło",
             "czy coś się pali", "jakie rzeczy się palą", "co wymaga reakcji", "co jest do zrobienia od ręki", "z czym się dziś zmierzyć", "najpilniejsze sprawy", "co mnie dziś czeka do zrobienia", "pokaż co jest pilne", "co jest do załatwienia", "co mam na liście spraw", "co robić"],
    "calendar": ["co mnie czeka w tym tygodniu", "co jutro", "co mam w kalendarzu", "jakie terminy w tym tygodniu", "co się dzieje jutro",
                 "jakie mam wydarzenia", "co mam zaplanowane", "kalendarz na ten tydzień", "co jest w planach", "jakie są najbliższe terminy",
                 "co mam jutro do zrobienia", "czy coś jutro wypada", "jakie przeglądy zbliżają się", "kiedy płatności",
                 "co w tym tygodniu", "najbliższe terminy", "co mam w przyszłym tygodniu", "jakie mam spotkania", "co wypada jutro", "co wypada w tym tygodniu",
                 "jakie terminy zbliżają się", "kiedy kolejny termin", "co jest zaplanowane na jutro"],
    "offers": ["jakie mam oferty", "ile ofert czeka", "które oferty wygasają", "czy są oferty bez odpowiedzi", "oferty do odnowienia",
               "ile ofert wysłałem", "która oferta wygasa najszybciej", "co z ofertami", "czy klienci odpowiedzieli na oferty", "oferty czekające na decyzję",
               "wygasające oferty", "ile wartych ofert czeka", "jakie wyceny wysłałem", "pokaż oferty bez odpowiedzi", "oferty po terminie", "które wyceny czekają na klienta", "czy oferty są jeszcze ważne", "jakie wyceny czekają na odpowiedź", "co z wysłanymi wycenami", "które oferty tracą ważność", "oferty bez reakcji klienta",
               "czy jakaś oferta wygasła", "ile ofert jest otwartych", "oferty dla {c}", "jaką ofertę ma {c}"],
    "orders": ["jakie mam zamówienia", "które zamówienie jest spóźnione", "ile zamówień czeka", "zamówienia po terminie", "co z zamówieniami",
               "jakie zamówienia są do zrealizowania", "czy jakieś zamówienie się spóźnia", "ile zamówień otwartych", "zamówienia klientów",
               "najstarsze zamówienie", "co mam do wysłania", "ile zamówień mam", "które zamówienia trzeba zrealizować", "zamówienie {c}",
               "co zamówił {c}", "spóźnione zamówienia", "zaległe zamówienia"],
    "health": ["czy w danych są błędy", "czy baza jest w porządku", "sprawdź dane", "czy wszystko się zgadza", "są jakieś błędy w bazie", "zdrowie bazy",
               "czy dane są spójne", "sprawdź spójność", "co poprawić w danych", "czy mam ujemne stany", "czy są nadpłaty", "kontrola danych",
               "czy coś jest nie tak z danymi", "sprawdź czy baza jest ok", "zrób kontrolę danych", "błędy w programie", "czy są duplikaty",
               "co jest źle w danych", "diagnostyka bazy", "czy są problemy w danych", "przejrzyj dane pod kątem błędów"],
    "production": ["pokaż produkcję {p}", "pokaż produkcję z wczoraj", "pokaż mi produkcję {p}", "wyświetl produkcję {p}", "jak wyglądała produkcja {p}", "ile wyprodukowałem {p}", "co produkowałem {p}", "produkcja {p}", "ile sztuk wyprodukowano {p}", "co zrobiłem w produkcji {p}",
                   "ile zleceń produkcyjnych {p}", "jaka była produkcja {p}", "ile wyszło z produkcji {p}", "co wyprodukowaliśmy {p}", "ile wytworzyłem {p}",
                   "historia produkcji {p}", "ile produktów powstało {p}", "ostatnia produkcja", "co ostatnio produkowałem", "ile mebli zrobiliśmy {p}", "ile sztuk zrobiłem {p}", "ile sztuk zrobiłem w warsztacie {p}", "ile zrobiłem sztuk {p}", "ile wykonałem sztuk {p}",
                   "wyniki produkcji {p}", "ile wyprodukowaliśmy", "co zeszło z linii {p}", "jakie produkty wytworzyłem {p}", "co ostatnio wyszło z warsztatu"],
    "recipe": ["z czego składa się {i}", "receptura {i}", "co potrzeba do {i}", "jakie materiały na {i}", "jaki skład ma {i}", "z czego robię {i}",
               "pokaż recepturę {i}", "co wchodzi w skład {i}", "jakie składniki ma {i}", "co jest potrzebne na {i}", "lista materiałów do {i}",
               "ile materiału idzie na {i}", "jaka jest receptura na {i}", "z czego jest zrobione {i}", "co zużywam na {i}", "co trzeba do zrobienia {i}", "co jest potrzebne do wykonania {i}", "czego potrzeba do zrobienia {i}", "rozpiska materiałowa {i}",
               "co do {i} potrzebuję", "jak się robi {i}", "ile desek na {i}", "z jakich elementów jest {i}"],
    "cost": ["ile kosztuje wyprodukowanie {i}", "jaki jest koszt wytworzenia {i}", "koszt produkcji {i}", "ile mnie kosztuje zrobienie {i}", "ile wychodzi koszt {i}",
             "jaki koszt własny ma {i}", "za ile mogę wytworzyć {i}", "za ile mogę zrobić {i}", "za ile jestem w stanie wykonać {i}", "koszt własny {i}", "ile kosztuje mnie {i}", "ile zapłacę za materiały na {i}", "kalkulacja kosztu {i}",
             "ile wyniesie koszt {i}", "za ile wytwarzam {i}", "koszt wytworzenia {i}", "ile materiałów kosztuje {i}", "koszt {i}", "ile mnie wychodzi {i}",
             "jaki jest mój koszt na {i}", "po jakim koszcie robię {i}", "ile kosztuje zrobić {i}", "wycena kosztów {i}"],
    "canmake": ["ile mogę wyprodukować {i}", "ile {i} zrobię z tego co mam", "ile {i} zbuduję z tego co mam", "ile {i} złożę z zapasu", "ile {i} zbuduję", "czy wystarczy materiałów na {i}", "ile {i} jestem w stanie zrobić", "na ile sztuk {i} mam materiał",
                "ile {i} wyprodukuję z zapasów", "czy mam materiał na {i}", "ile jeszcze zrobię {i}", "ile {i} da się zrobić", "jak dużo {i} mogę zrobić",
                "czego brakuje do zrobienia {i}", "co ogranicza produkcję {i}", "czy mogę zrobić {i}", "ile {i} z obecnych materiałów", "wystarczy na {i}",
                "ile sztuk {i} mogę teraz wyprodukować", "mam materiał na ile {i}", "maksymalna produkcja {i}", "jaki materiał kończy się do {i}", "ile {i} wyjdzie z magazynu"],
    "profit": ["jaka marża {p}", "ile zarobiłem na czysto {p}", "jaki mam zysk {p}", "który produkt zarabia najwięcej", "na czym zarabiam najwięcej",
               "gdzie tracę", "najbardziej opłacalny produkt", "co się najbardziej opłaca", "jaka jest rentowność {p}", "które produkty są nierentowne",
               "jaki mam wynik {p}", "jaka średnia marża {p}", "co przynosi największy zysk", "na czym tracę pieniądze", "ile zostaje mi po kosztach {p}",
               "który towar ma najlepszą marżę", "najgorsza marża", "ile zysku {p}", "czy jestem na plusie {p}", "rentowność produktów", "ile mi zostaje z przychodu {p}"],
    "topclients": ["kto jest moim największym klientem", "najlepsi klienci", "kto kupuje najwięcej {p}", "którzy klienci kupują najwięcej", "najważniejszy klient",
                   "kto zrobił największe zakupy {p}", "top klienci {p}", "kto jest mi najwięcej wart", "z kim robię największy obrót {p}", "ranking klientów",
                   "jaki klient przynosi najwięcej {p}", "najwięksi odbiorcy", "kto u mnie najwięcej wydał {p}", "najlepszy klient {p}", "który klient jest najlepszy",
                   "kto dał mi największy przychód {p}", "stali klienci", "kto zamawia najczęściej", "klienci według sprzedaży {p}", "kto generuje największy obrót"],
    "open": ["otwórz {t}", "przejdź do {t}", "idź do {t}", "pokaż {t}", "zabierz mnie do {t}", "wejdź w {t}", "chcę zobaczyć {t}", "otwórz zakładkę {t}",
             "przełącz na {t}", "pokaż mi {t}", "otwórz mi {t}", "przenieś mnie do {t}", "chcę do {t}", "otwieraj {t}", "włącz {t}", "przejdź na {t}"],
}

OTHER = ["poleć mi dobry film", "poleć mi książkę", "poleć dobrą restaurację", "polecisz jakiś serial", "poleć mi dobrą muzykę", "jaka dziś pogoda we Wrocławiu", "jaki to gatunek ptaka", "jaka jest stolica Włoch", "jaka jest pogoda", "przepis na ciasto", "kto wygrał mecz", "opowiedz o historii Polski", "napisz wiersz", "jak ugotować ryż", "ile to jest 2 plus 2",
         "który mamy rok", "jaki jest sens życia", "kim był Napoleon", "jak się nazywa stolica Francji", "polecisz mi film", "co na obiad", "ile kosztuje bilet do Krakowa",
         "jak naprawić rower", "co to jest fotosynteza", "tłumacz po angielsku dzień dobry", "jak zawiązać krawat", "gdzie jest najbliższa apteka", "kiedy są święta",
         "jak być szczęśliwym", "czy będzie padać", "jak schudnąć", "napisz mi maila do szefa", "zrób mi kawę", "jak działa silnik", "co to jest bitcoin", "ile ma lat księżyc",
         "jaka będzie pogoda jutro", "co jutro w telewizji", "kto zostanie mistrzem świata", "opowiedz o Warszawie", "opowiedz mi bajkę", "kto wygra wybory", "jak dojechać do Gdańska", "co słychać na świecie", "jaki jest dzisiaj dzień tygodnia", "jak się nazywa najwyższa góra", "podaj przepis na zupę", "ile kalorii ma banan", "co to znaczy słowo ambiwalencja", "jak poprawić samopoczucie", "{c}", "{i}", "{c} {i}", "{i}", "{i}", "{i}", "{c}", "klient {c}", "towar {i}", "pokaż {c}", "znajdź {i}", "szukaj {c}", "karta klienta {c}", "informacje o {c}", "info {i}", "{i} {c}",
         "asdf", "qwerty", "aaa", "xyz abc", "hmm", "no", "tak", "nie", "ok", "yyy", "test", "123", "eee tego tego", "nie wiem", "może później"]

FILLERS_PRE = ["", "", "", "", "pieseł ", "piesel, ", "słuchaj ", "proszę ", "hej, ", "a ", "no to ", "a powiedz ", "powiedz mi ", "pokaż ", "chciałbym wiedzieć ",
               "mógłbyś sprawdzić ", "czy możesz powiedzieć ", "ej ", "teraz ", "dobra, "]
FILLERS_POST = ["", "", "", "", " proszę", " szybko", " dzięki", " pieseł", " na teraz", " jeśli możesz", " z góry dzięki"]


def _typo(w: str, rng: random.Random) -> str:
    if len(w) < 4:
        return w
    i = rng.randrange(1, len(w) - 1)
    k = rng.random()
    if k < 0.35:
        return w[:i] + w[i + 1:]                       # brak litery
    if k < 0.65:
        return w[:i] + w[i + 1] + w[i] + w[i + 2:] if i + 2 <= len(w) else w     # zamiana sasiednich
    if k < 0.85:
        return w[:i] + w[i] + w[i:]                    # podwojona litera
    return w[:i] + rng.choice("aeiousnrtlk") + w[i + 1:]      # inna litera


# grupy synonimow (zamiana pojedynczych slow): poszerza slownictwo bez pisania szablonow od nowa
SYN = [["pokaż", "wyświetl", "podaj", "daj mi", "wypisz", "pokaż mi"], ["sprawdź", "zerknij na", "zobacz", "przejrzyj"],
       ["klienci", "kontrahenci", "odbiorcy", "nabywcy"], ["klientów", "kontrahentów", "odbiorców"], ["towar", "produkt", "wyrób", "pozycja"],
       ["sprzedałem", "sprzedaliśmy", "sprzedałem łącznie"], ["zarobiłem", "zarobiliśmy", "wyciągnąłem"], ["wydałem", "wydaliśmy", "zapłaciłem"],
       ["zrobić", "wykonać", "wyprodukować", "wytworzyć"], ["zrobię", "wykonam", "wyprodukuję"], ["dziś", "dzisiaj", "teraz"],
       ["największy", "najwyższy", "największe"], ["najwięcej", "najbardziej"], ["zaległości", "zaległe płatności", "nieopłacone faktury", "przeterminowane należności"],
       ["wisi", "jest winien", "zalega", "jest dłużny"], ["kończy", "wyczerpuje", "ubywa"], ["skończy się", "wyczerpie się", "się skończy"],
       ["pilne", "najważniejsze", "palące", "najpilniejsze"], ["błędy", "problemy", "nieprawidłowości", "usterki"], ["dane", "baza", "dane w programie"],
       ["materiały", "składniki", "surowce", "elementy"], ["terminy", "wydarzenia", "sprawy", "zdarzenia"], ["ofert", "wycen", "propozycji"],
       ["mam", "posiadam", "mamy"], ["ile", "jaka jest liczba", "ile w sumie"], ["cena", "stawka", "kwota"], ["koszt", "wydatek", "cena zakupu"]]
_SYN_MAP: dict[str, list[str]] = {w: grp for grp in SYN for w in grp if " " not in w}


def synonyms(text: str, rng: random.Random, p: float = 0.35) -> str:
    out = []
    for w in text.split(" "):
        grp = _SYN_MAP.get(w.lower())
        out.append(rng.choice(grp) if grp and rng.random() < p else w)
    return " ".join(out)


_DIAC = str.maketrans("ąćęłńóśźżĄĆĘŁŃÓŚŹŻ", "acelnoszzACELNOSZZ")


def augment(text: str, rng: random.Random) -> str:
    if rng.random() < 0.40:
        text = text.translate(_DIAC)
    if rng.random() < 0.30:
        ws = text.split(" ")
        j = rng.randrange(len(ws))
        ws[j] = _typo(ws[j], rng)
        text = " ".join(ws)
    if rng.random() < 0.25:
        text = text.lower()
    if rng.random() < 0.20:
        text = text.rstrip("?")
    elif rng.random() < 0.35:
        text += "?"
    return text


def generate(n: int = 8000, seed: int = 7, clients: list[str] | None = None, items: list[str] | None = None) -> list[tuple[str, str, str]]:
    """Zwraca (tekst, intencja, modul). clients/items - dodatkowe nazwy z Twojej bazy (personalizacja)."""
    rng = random.Random(seed)
    cl = list(CLIENTS) + list(clients or [])
    it = list(ITEMS) + list(items or [])
    out: list[tuple[str, str, str]] = []
    keys = list(T) + ["other"]
    for k in range(n):
        intent = keys[k % len(keys)]
        tab = ""
        if intent == "other":
            tpl = rng.choice(OTHER)
        else:
            tpl = rng.choice(T[intent])
        txt = tpl
        if "{t}" in txt:
            tab = rng.choice(TABS)
            txt = txt.replace("{t}", rng.choice(TAB_WORDS[tab]))
        txt = txt.replace("{c}", rng.choice(cl)).replace("{i}", rng.choice(it)).replace("{p}", rng.choice(PERIODS))
        if intent not in ("greet", "thanks", "who", "joke", "other", "open") and rng.random() < 0.5:
            txt = rng.choice(FILLERS_PRE) + txt + rng.choice(FILLERS_POST)
        if intent not in ("greet", "thanks", "other") and rng.random() < 0.55:
            txt = synonyms(txt, rng)
        out.append((augment(txt.strip(), rng), intent, tab))
    return out
