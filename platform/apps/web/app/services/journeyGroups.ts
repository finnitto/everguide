export type ServiceChoice = { id:string; label:string };
export type JourneyGroup = { id:string; title:string; description:string; icon:string; choices:ServiceChoice[] };

// Categories are backed by the directory's provider types. Some listings may
// not be available yet; these groups do not claim that every provider offers
// every example named in the group.
export const journeyGroups:JourneyGroup[] = [
  { id:"care", title:"Funeral care and specialist help", description:"Find someone to help with funeral care or bringing a person home from abroad.", icon:"✳", choices:[{id:"funeral_director",label:"Funeral directors"},{id:"direct_cremation",label:"Direct cremation"},{id:"repatriation",label:"Repatriation specialists"}] },
  { id:"places", title:"Places for the funeral", description:"Explore places for a burial or cremation and ask about arrangements and access.", icon:"⌖", choices:[{id:"cemetery",label:"Cemeteries"},{id:"crematorium",label:"Crematoria"},{id:"woodland_burial",label:"Natural burial grounds"}] },
  { id:"gathering", title:"Gathering after the funeral", description:"Find a place to gather, or help with food and refreshments.", icon:"☕", choices:[{id:"hospitality_venue",label:"Venues"},{id:"caterer",label:"Caterers"},{id:"transport",label:"Transport"}] },
  { id:"personal", title:"Personalising the occasion", description:"Explore flowers, music and people who can help lead or share a service.", icon:"♡", choices:[{id:"florist",label:"Florists"},{id:"musician",label:"Musicians"},{id:"celebrant",label:"Celebrants"},{id:"audio_visual",label:"Audio and livestreaming"}] },
  { id:"remember", title:"Remembering someone", description:"Find help with memorials, keepsakes and printed items.", icon:"◇", choices:[{id:"memorial_provider",label:"Memorial providers"},{id:"stationery",label:"Printers and stationers"}] },
  { id:"online", title:"Online remembrance", description:"Explore online places to share memories and create a tribute.", icon:"◎", choices:[{id:"online_memorial",label:"Online memorial platforms"}] },
];

export const categoryQuestions:Record<string,string[]> = {
  direct_cremation:["What is included in the price, and what costs extra?", "Where will the person be cared for and cremated, and how are ashes returned?"],
  repatriation:["Which countries do you work with, and who handles the paperwork?", "What is included in the estimate, and what may cost extra?"],
  cemetery:["Who operates the site, and which burial options are available?", "What are the current fees, access arrangements and memorial rules?"],
  woodland_burial:["What burial options are available, and who operates the ground?", "What are the fees, access arrangements and rules for memorials?"],
  crematorium:["What services and facilities are available?", "What are the current fees and accessibility arrangements?"],
  hospitality_venue:["How many people can the venue accommodate, and is it accessible?", "What food, refreshments and other costs are included?"],
  caterer:["Where do you deliver or serve, and can you meet dietary needs?", "What is included in the quote, including delivery and staff?"],
  transport:["Which areas do you cover, and can you accommodate access needs?", "What is included in the quote and how long is the booking?"],
  florist:["What flowers or tributes can you provide, and where do you deliver?", "What is included in the price, and when should I order?"],
  musician:["What music or services can you provide, and where do you travel?", "Does your quote include equipment and any travel costs?"],
  celebrant:["What kind of service can you help create, and which areas do you cover?", "What preparation and attendance are included in the fee?"],
  audio_visual:["Can you provide the sound, recordings or livestream needed?", "What equipment, access arrangements and costs are involved?"],
  memorial_provider:["What memorials or keepsakes do you make, and what are the costs?", "Check the burial authority’s rules before ordering a memorial for a grave."],
  stationery:["What printed items can you provide, and when could they be ready?", "Does the quote include design, proofs, printing and delivery?"],
  online_memorial:["What does the platform cost, and who can see or manage the tribute?", "Check its privacy, moderation, donation arrangements and terms before sharing."],
};
