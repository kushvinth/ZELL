# Data sources

Keep these credits when you share ZELL or a copy of its data. The licenses belong to the data, not to
ZELL's code.

| File | What it is for | Source | License |
| --- | --- | --- | --- |
| `States.json` | The provinces where people live | [Countries States Cities Database](https://github.com/dr5hn/countries-states-cities-database) | ODbL 1.0 |
| `countries.csv`, population | How many people to draw from each country | [World Bank, SP.POP.TOTL](https://data.worldbank.org/indicator/SP.POP.TOTL), 2025. GeoNames where the World Bank has no figure | CC BY 4.0 |
| `countries.csv`, names and centres | Finding a country by name and placing it on the map | Countries States Cities Database, GeoNames | ODbL 1.0, CC BY 4.0 |
| `cities.csv` | Finding the places people say they are leaving for | [GeoNames](https://www.geonames.org), `cities15000`: capitals and cities of 150,000 or more | CC BY 4.0 |
| `occupations.csv` | Drawing an occupation | Written for ZELL. The weights are rough worldwide guesses, not statistics | MIT, like the code |
| `sample.zell` | The sample study | Recorded with ZELL and a local model. Nobody in it is real | MIT, like the code |
| `frontend/public/atlas.json` | The map ZELL draws without a map server | [Natural Earth](https://www.naturalearthdata.com) 1:50m outlines, with labels from the files above | Public domain, and the licenses above |

Natural Earth draws borders as they are controlled on the ground. That isn't a statement about who they
belong to.

Names come from [Faker](https://github.com/joke2k/faker) (MIT). Some countries have no name list of their
own and borrow from a neighbour with similar customs. Ages follow the rough shape of the world's adult
population.

To draw occupations from your own statistics, point `ZELL_OCCUPATIONS` at a CSV with the same columns:
`label`, `group`, `weight`, `min_age` and `max_age`.
