PRESETY WYGLĄDU ASYSTENTKI
==========================
Każdy podfolder tego katalogu to osobna postać, np.:

  presets/Reksio/idle.png   (wymagany)
  presets/Reksio/blink.png  talk.png  happy.png  worry.png  sleep.png   (opcjonalne)
      - brakujący stan = idle; brakujący sleep = blink (oczy zamknięte)
  presets/Reksio/blink_sheet.png, talk_sheet.png, tail_sheet.png   (opcjonalne arkusze klatek)
  presets/Reksio/preset.json   (opcjonalny):
      {"name": "Pies Reksio",          nazwa w menu
       "width": 132,                    szerokość postaci w oknie (px, 48-320)
       "frames": {"blink": 4, "talk": 4},  liczba klatek w arkuszach (bez tego liczone z proporcji idle)
       "persona": "piesel"}             kto mówi: "piesel" (pies, „znalazłem”, psie żarty)
                                        albo "asystentka" („znalazłam”, bez psich zwrotów)
      - bez "persona": preset z arkuszem ogona (tail_sheet.png) albo ze słowem „pies”/„dog”
        w nazwie mówi jako Pieseł, każdy inny jako asystentka

Formaty: PNG lub SVG, przezroczyste tło, wszystkie stany w tym samym kadrze.
Arkusz klatek: klatki tej samej wielkości obok siebie, w jednym rzędzie.

Dodawanie: kliknij asystentkę -> „Wygląd” -> „Importuj preset z pliku ZIP…” albo „z folderu…”.
