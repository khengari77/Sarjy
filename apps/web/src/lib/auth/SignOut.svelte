<script lang="ts">
  import LogOut from '../ui/icons/LogOut.svelte';
  import './signout.css';
</script>

<form method="POST" action="/logout" class="signout-form">
  <button type="submit" class="icon-button signout-button" aria-label="Sign out" title="Sign out">
    <LogOut />
  </button>
</form>
