"""The words Street Run makes its people and crews of. All are made up; none is longer than its place on a card."""
# Said behind an optional word in front: "Kano", "Big Kano".
PEOPLE = """Kano Silva Moss Vega Pike Rico Duke Frost Lark Nash Stone Tank Wren Zed Cole Flint Brick Ziddle Rocko Vanta Mistral Gordo Pikka Sloane Turbo
Ajax Alba Amaro Andro Anvil Apache Aro Astro Atlas Axel Bandit Banjo Baro Basso Bayo Bazil Beppe Bishop Bixby Blaze Bolt Bongo Boro Bosko Bravo Brio Bronx Bruno Buck Bugsy
Buzz Caio Calypso Cargo Caspar Castro Cato Chaka Chico Chino Cinder Cisco Clay Clutch Cobra Coda Coco Comet Copper Corso Cosmo Crash Cruz Cuba Curro Cyrus Dago Damo Dante Darko
Dash Dax Delgo Denzo Dex Diablo Diego Digger Dino Disco Dito Django Dodge Domino Dorado Drago Drift Drum Dusty Echo Eddo Egon Elko Ember Enzo Esco Ezra Fabio Falco Fango
Faro Fausto Felix Fenn Fido Finto Fizz Flash Flick Flip Flux Fonzo Fox Franco Frisco Fuego Fury Fuse Gallo Gatto Gemini Ghost Gino Gizmo Goro Grim Gringo Grit Guapo Gusto Hamza
Haze Hawk Hector Hex Hobo Hollis Hugo Hunter Iago Ibis Idris Igor Iko Indio Inky Ivo Jabba Jackal Jago Jax Jazz Jet Jiro Jojo Joker Jomo Juba Juju Junior Kaiser Kali Karma Kazo
Keko Kenzo Khan Kiko Kilo Kito Klaus Knox Koba Kojo Koko Krash Kruz Kudo Kuma Kwame Laser Lasso Lazlo Leo Levi Lico Lobo Loco Logan Loki Lucho Lupo Mac Mago Maki Makoto Malo Mambo
Manu Marco Mars Marvo Maso Matrix Maz Memo Menno Mico Mika Milo Mingo Mirko Mojo Momo Monk Moro Moto Muso Nacho Nando Naz Neko Nero Nico Nilo Ninja Nitro Nix Noko Nomad Nova Nuno
Oboe Obi Odin Oki Omar Onyx Orso Oscar Otis Otto Ozzo Pablo Paco Paz Pepe Pesto Phantom Pharo Piko Pilot Pino Pinto Pippo Pogo Polo Poncho Porto Presto Primo Prince Psycho Puma Quake
Quasar Quico Quinto Radar Rafa Raldo Rambo Ranger Rascal Raven Razor Rebel Reggo Remo Renzo Rhino Riff Ringo Rio Ritmo Roko Rolo Romeo Ronin Roque Rover Rudo Rufus Rumba Rush Sable
Saba Saint Sako Salsa Samba Sando Santo Sarge Scar Scout Seko Senna Shadow Shaka Shiro Sico Sierra Silko Simba Siro Sketch Skip Slick Smokey Snake Sokol Solo Sonic Spark Spider Spike
Stitch Storm Strobo Sumo Sushi Swift Tabor Taco Taiko Tango Tarek Taz Tempo Tex Tiago Tiger Tino Titan Tito Toby Tomba Tonio Topaz Torro Toto Trigger Trix Tuco Tyson Ugo Ultra Umbo
Uno Uri Uzo Valdo Valeo Vasco Vector Velo Venom Vico Viktor Viper Vito Vulcan Waldo Wasp Wiz Wolf Xeno Yago Yoyo Yuri Zaza Zebra Zeno Zeus Ziggy Zorro Zulu
Ayo Bea Bo Eden Finn Gus Izzy Jo Kit Lex Mina Noor Oak Pax Quinn Rue Sol Tess Uma Val Wes Xia Yaz Zola
Arlo Bina Cleo Fleur Gio Hadi Jade Kai Lumi Nia Pio Remy Suki Tia Umi Vera Wynn Yara Zuri Banks Bells Berry Blue Boots
Breeze Chalk Chip Dune Dust Glint Halo Ink Kite Lake Leaf Mint Moon Pip Plum Rain Reef Rook Salt Silk Snow Sun Tide Volt
West Wild Zip Akio Amel Aziz Bari Bas Beni Beto Ciro Dara Didi Femi Gabi Hana Ines Javi Kofi Lalo Leon Lina Luca Luz
Mai Mari Nala Nori Rei Rina Rosa Sami Sora Timo Toni Vida Yuki Zara""".split()
FRONT = "Big Lil El Don Mad Doc Old Fly Kid Ice Ace Sir Red Mc DJ Da".split()
# One line a crew's style (STYLES in crew_run.py), so that its name says what is coming.
CREWS = """Rapid Turbo Speed Swift Express Nitro Flash Jet
Iron Heavy Concrete Granite Brutal Steel Raging Savage
Fancy Magic Silky Disco Golden Velvet Dizzy Groovy
Locked Sleepy Guarded Barbed Frozen Walled Stone Patient
Loaded Sniping Red Burning Laser Blazing Atomic Rocket
Lone Royal Solo Chosen Holy Crowned Famous Noble
Union Common United Sunday Local Plain Honest Steady
Twin Double Mirror Paired Two-Tone Split Duo Echo
Rusty Broken Dusty Crooked Ragged Hungry Stray Lucky
Night Shadow Midnight Neon Ghost Phantom Dark Silent
Sly Loose Street Crafty Clever Smooth Quick Smart
Deep Low Solid Tight Tough Blind Cold Calm
Hot Loud Wild Sharp Fierce Angry Bold High
Late Last Final Grand Prime First Pure Top
Ocean River Canal Bay Port Shore Coast Island
North East South West Uptown Hill Lower Upper""".split("\n")
CREWS = [line.split() for line in CREWS]
GANGS = """Wolves Lions Rats Kings Shift Sharks Crows Bulls Foxes Tigers Cobras Vipers Hawks Dogs Bears Eagles Panthers Jackals Hornets Pirates Bandits Rebels Rascals Outlaws Nomads Raiders
Rovers Rangers Riders Rollers Runners Rockers Ravens Rhinos Dragons Devils Saints Angels Demons Ghosts Giants Titans Knights Ninjas Vandals Vikings Gators Goats Geckos Monkeys Mambas Magpies
Comets Rockets Pistons Hammers Bricks Blocks Tiles Bolts Chains Dynamos Dukes Aces Jokers Jesters Sultans Barons Bosses Bakers Butchers Barbers Drummers Dockers Miners Masons Welders
Roofers Cabbies Corners Alleys Rooftops Yards Tunnels Bridges Towers
Arrows Blades Bells Caps Clocks Coils Jets Kicks Lamps Lines Locks Piers Rails Rings Skates Steps Stars Sticks Stones Wheels Wings
Buskers Chefs Crews Divers Drifters Flyers Guards Guides Makers Pilots Sailors Skaters Traders Walkers Waves Owls Wasps Pumas Snakes Lynx Orcas Swifts""".split()
