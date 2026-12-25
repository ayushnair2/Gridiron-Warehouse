-- distance bands must account for every attempt and make, and nobody makes more than they try
select *
from {{ ref('fct_kicker_game') }}
where fg_att <> fg_att_under_40 + fg_att_40_49 + fg_att_50
   or fg_made <> fg_made_under_40 + fg_made_40_49 + fg_made_50
   or fg_made > fg_att
   or pat_made > pat_att
