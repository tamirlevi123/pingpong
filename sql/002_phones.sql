-- Players' phone numbers, so the coach can send each player their link on WhatsApp.
-- Only the coach link can read or change them.
alter table players add column if not exists phone text;

create or replace function set_phone(coach text, k text, ph text default '') returns boolean
language plpgsql security definer set search_path = public as $$
begin
  if not is_coach(coach) then raise exception 'not coach'; end if;
  update players set phone = nullif(regexp_replace(coalesce(ph, ''), '[^0-9+]', '', 'g'), '') where key = k;
  return true;
end $$;

create or replace function get_data(p text default '', coach text default '') returns json
language plpgsql stable security definer set search_path = public as $$
declare c boolean := is_coach(coach); mk text; mn text;
begin
  select key, name into mk, mn from players where key = p;
  return json_build_object(
    'games', (select coalesce(json_agg(json_build_object('id',id,'round',round,'date',coalesce(date,''),'time',coalesce(time,''),
        'home',home,'away',away,'hs',home_score,'as',away_score,'played',played,'hp',hp,'ap',ap,'rub',rub)), '[]') from games),
    'lineups', (select coalesce(json_object_agg(game, players), '{}') from lineups),
    'isCoach', c, 'me', coalesce(mn, ''), 'myKey', coalesce(mk, ''),
    'players', case when c
      then (select coalesce(json_agg(json_build_object('name',name,'key',key,'phone',coalesce(phone,'')) order by name), '[]') from players)
      else (select coalesce(json_agg(json_build_object('name',name) order by name), '[]') from players) end,
    'avail', case
      when c then (select coalesce(json_object_agg(k, v), '{}') from (select key k, json_object_agg(game, status) v from avail group by key) s)
      when mk is not null then json_build_object(mk, (select coalesce(json_object_agg(game, status), '{}') from avail where key = mk))
      else '{}'::json end);
end $$;

grant execute on function set_phone(text, text, text) to anon;
select 'ready' as status;
