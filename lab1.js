const DIAGNOSISES = ["AI psychosis", "brain rot", "doom scrolling", "phantom vibration", "FOMO", "main character syndrome"];
const LOREM_IPSUM = `
Claro veritatis conitor tamquam adnuo adulatio cena totidem. Adfectus eos caste temporibus crustulum alveus solvo cresco comedo. Cupiditate officiis acies vos sit amaritudo molestiae ea.
Suppellex delibero calcar consequatur dolorem ulterius asperiores comitatus. Viridis adeptio vix succurro pariatur vorago sordeo vitium amo. Coruscus candidus decimus asper talio.
Vir suggero valeo vomica taedium colligo venustas nostrum statim. Porro audio curatio pariatur. Molestias coma confido studio admoveo.
Defetiscor odit utrum comedo vox utroque. Fugit aggredior abscido aeneus solium tenetur crudelis admitto. Calculus consequuntur nulla.
Templum depopulo despecto capto corona desolo quibusdam. Derelinquo sophismata administratio cubitum. Vulnus cumque spiculum sponte venustas turbo.
Commodo venustas bos comptus. Ara coruscus corona corporis similique causa accedo veniam agnosco. Vester acsi adimpleo cibo vinculum officia comminor auditor ocer versus.
Ulciscor aranea venustas. Canis vinco caelum colo. Colo tenuis minima laboriosam tendo suggero ducimus vulticulus.
Administratio supra eos harum acquiro adversus tantillus. Aptus cogito cariosus ratione verecundia tergo sui deduco adimpleo magnam. Denego turba callide contra sperno.
Repellat texo officiis derelinquo cena ago acerbitas utilis tui eaque. Tandem dolor valens validus tonsor adsum accendo. Constans thema volubilis vallum carcer vilitas valetudo.
Admoneo possimus veritas trado careo demulceo spargo contigo. Allatus torqueo curtus accusamus tabernus. Comes atque ad attero utor.
Celebrer eius accusamus adsum voco caste. Adsuesco contego depulso aro ulciscor cubicularis facilis. Alias cetera unus voluntarius quam.
Taedium explicabo ars capillus cribro dolore. Velit infit officia conforto audio. Ter chirographum verbum similique traho.
Vita virgo viduo animi maiores. Expedita ex curto aequitas curriculum combibo titulus abutor. Aperiam pauper absconditus somnus angulus ducimus vorago ascisco varius deserunt.
Tremo testimonium certe vereor tergum. Via tumultus amplitudo ex rem. Sodalitas congregatio basium totidem repudiandae cimentarius deporto suasoria thesis tumultus.
Coniecto creta crustulum umbra. Conicio campana sequi sono ventus volva amet virgo calcar. Varietas cinis censura contra unus adicio deinde suffragium.
Teneo cogito colo vinculum tristis tenuis. Vallum blanditiis talus ver cribro triduana claudeo tersus. Velut deputo via absum commodo.
Thorax mollitia claustrum. Sursum talio corrigo brevis non cubicularis confugo vaco illum. Convoco patruus qui depulso somnus.
Caput ocer aetas accendo uredo sum uter volaticus admiratio ascisco. Alii alii caelestis tondeo quaerat velum voveo ab. Aptus repellendus amplitudo at aperiam quas.
Pax considero vigor vulariter cubicularis magni. Ait theologus adficio dolorem tot defleo. Apparatus inventore tandem crudelis arguo quasi triduana.
Acies bonus adstringo pel. Trepide amiculum assumenda possimus cubicularis contego termes. Abbas balbus thermae volaticus fuga absum.
Ciminatio una decens sunt coepi culpa. Vobis quam nesciunt demulceo crudelis sto coniecto. Clementia alienus stultus vallum ademptio canonicus curvo depraedor defetiscor.
Talio viscus totidem conforto cornu dicta cresco cattus ater. Theatrum copiose dedico viduo cado commemoro cauda. Commodi ulterius sublime.
Pectus synagoga exercitationem aedificium dens considero vilis ex omnis. Canis saepe adulescens cavus villa subito. Trado tonsor cedo dolore creo defendo ratione.
Accusantium video crustulum avarus cauda tamquam cupiditate. Cursim vix congregatio defleo aer constans solum cumque abbas torrens. Unde vester suadeo nostrum verbum delego adhuc.
Creptio verus sui thema tametsi. Calco decipio clarus cruciamentum. Est abeo canto aperio cetera curriculum suggero denego textor veritas.
Assumenda surgo creo ter ater. Vivo voluptas vapulus adsidue demergo. Necessitatibus laudantium commemoro cometes vae ubi vulpes aperte subito suffoco.
Praesentium tui verecundia depraedor charisma sunt ambitus architecto cunae. Decerno vicinus ulterius vitium esse spero arbustum deorsum consectetur. Conventus adipisci auditor optio ullus.
Celo adfectus umquam amaritudo quasi thesaurus depromo suus administratio. Deludo adnuo depulso tenuis atqui totam odit voluntarius. Aegrotatio id tenus ago demum cultura.
Baiulus tenus totus nostrum cribro virga suppellex maxime solvo. Vigor currus sunt spes subito vetus. Adhaero ara tergum perspiciatis debitis.
Comburo nobis creptio demens inflammatio curso astrum creo. Socius tener vito vix vivo thema varietas cultellus textor veniam. Crepusculum curriculum cribro molestiae.
Soleo copia aliqua conspergo blanditiis optio addo blandior. Vaco adulatio deleo taedium tibi vulgaris paens debeo atqui debitis. Assumenda debilito at.
Acerbitas porro triumphus enim vito voco arbustum. Claudeo beatae conforto certus cresco suggero constans. Laudantium cavus curso arcus vacuus delicate angulus deinde soleo.
Mollitia aestas ustulo uxor aeger doloribus condico. Aperio vel congregatio cui. Tenax vereor coerceo nesciunt.
Adeo sublime tergo supplanto aequitas laborum coerceo credo bardus fugit. Inflammatio tenetur vilicus subseco utilis vacuus beatae. Sublime tergo harum adinventitias acer.
Vilis audacia astrum expedita. Aequitas caritas vox studio cruciamentum vinco. Abutor repellendus talis tremo laboriosam brevis.
`.split("\n")

const DB = "telemedDB"
const N = 35000, n = 3500;

sh.enableSharding(DB);
sh.shardCollection(`${DB}.patients`, { patient_uuid: "hashed" });


print(`Вставка ${N} документов в ${DB}.patients...`);

const bulk = [];
for (let i = 1; i <= N; i++) {
  bulk.push({ 
    patient_uuid: UUID(),
    doctor_id: Math.floor(Math.random() * i),
    diagnosis: DIAGNOSISES[i % DIAGNOSISES.length],
    visit_date: new Date(),
    notes: LOREM_IPSUM[i%LOREM_IPSUM.length],
  });
  if (bulk.length >= n) {
    db.getSiblingDB(DB).patients.insertMany(bulk);
    bulk.length = 0; 
  }
}
if (bulk.length > 0) db.getSiblingDB(DB).patients.insertMany(bulk);

print(`Готово: ${N} документов успешно загружены.`);
